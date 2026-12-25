import { useEffect, useState } from "react";
import { api, withRetry } from "./api.js";
import { Info } from "./icons.jsx";

// "What's rising" (HIR-232, redesigned HIR-1306): the skills required by a larger or smaller
// share of open jobs in the last 4 weeks than in the 4 weeks before, for one place and job
// family.
//
// A standalone panel on purpose: it makes its own request and takes only the place and the
// family, so the homepage rework can put it anywhere. The server does all the arithmetic
// and all the holding back (too few jobs, a city or a skill too new to compare); this draws
// the rows in the order they arrive and words the "not enough data yet" answers.
//
// It reads place and family only. The page's other controls (seniority, German, degree,
// time window) do not narrow it: each period needs as many jobs behind it as it can get.

const pct = (n) => `${Math.round(n)}%`;
const deltaPts = (s) => Math.round(s.current_share) - Math.round(s.previous_share);
const formatDelta = (d) => {
  const n = Math.abs(d);
  const unit = n === 1 ? "pt" : "pts";
  if (d > 0) return `+${n} ${unit}`;
  if (d < 0) return `−${n} ${unit}`;
  return `0 ${unit}`;
};

// "2027-01-03" → "3 January". The server sends a calendar day, so it is read as UTC and
// never shifts by the reader's time zone.
export const dayMonth = (iso) => new Date(`${iso}T00:00:00Z`)
  .toLocaleDateString("en-GB", { day: "numeric", month: "long", timeZone: "UTC" });

// Why there is nothing to show, in a sentence. `place` is the name a person reads.
export function waiting(data, place, role) {
  if (data.reason === "new_city" && data.ready_from) {
    return `Jobs in ${place} have not been collected for long enough to compare two 4-week periods. `
      + `This fills in from about ${dayMonth(data.ready_from)}.`;
  }
  if (data.reason === "few_jobs") return `Too few open ${role} in ${place} over the last 8 weeks to compare.`;
  return "";
}

// With no city chosen the server leaves out places collected too recently to compare
// (HIR-442) and names them; this says which, grouped by the day they join.
export function leftOut(data) {
  const excluded = (data.places?.excluded ?? []).filter((w) => w.ready_from);
  if (!data.places?.included?.length || !excluded.length) return "";
  const byDay = new Map();
  for (const w of excluded) byDay.set(w.ready_from, [...(byDay.get(w.ready_from) ?? []), w.place]);
  const parts = [...byDay].sort(([a], [b]) => a.localeCompare(b))
    .map(([day, places]) => `${places.join(", ")} (from ${dayMonth(day)})`);
  return `Not yet counted, collected too recently to compare: ${parts.join("; ")}.`;
}

function RowBody({ skill, direction, maxDelta, total, before, clickable }) {
  const d = deltaPts(skill);
  const barWidth = Math.max(12, Math.round((Math.abs(d) / maxDelta) * 100));
  const counts = `${skill.current_count} of ${total} jobs, was ${skill.previous_count} of ${before}`;
  return (
    <>
      <span className="rising-name">{skill.display}</span>
      <span className={`rising-track ${direction}`} aria-hidden="true">
        <span className={`rising-fill ${direction}`} style={{ width: `${barWidth}%` }} />
      </span>
      <span className={`rising-delta ${direction}`}>{formatDelta(d)}</span>
      <span className="rising-range">
        {pct(skill.previous_share)} → {pct(skill.current_share)}
        <span className="sr"> ({counts})</span>
      </span>
      {clickable && <span className="rising-chev" aria-hidden="true">›</span>}
    </>
  );
}

function Rows({ title, rows, direction, maxDelta, total, before, onSelect }) {
  return (
    <div className="rising-col">
      <h3>{title}</h3>
      {rows.length ? (
        <ul className="rising-list">
          {rows.map((s) => {
            const counts = `${s.current_count} of ${total} jobs, was ${s.previous_count} of ${before}`;
            const tip = `${s.display}: ${counts}${onSelect ? ". Click to filter jobs." : ""}`;
            return (
              <li key={s.skill_id}>
                {onSelect ? (
                  <button
                    type="button"
                    className="rising-item clickable"
                    onClick={() => onSelect(s.skill_id)}
                    aria-label={`Filter jobs by ${s.display}`}
                    title={tip}
                  >
                    <RowBody skill={s} direction={direction} maxDelta={maxDelta} total={total} before={before} clickable />
                  </button>
                ) : (
                  <div className="rising-item" title={tip}>
                    <RowBody skill={s} direction={direction} maxDelta={maxDelta} total={total} before={before} clickable={false} />
                  </div>
                )}
              </li>
            );
          })}
        </ul>
      ) : <p className="dim none">None by a point or more.</p>}
    </div>
  );
}

// The drawing, apart from the request, so it can be tested without a server.
export function RisingView({ data, place, role, onSelect }) {
  if (!data) return null;
  const ok = data.status === "ok";
  const excluded = ok ? leftOut(data) : "";
  const method = `Share of open ${role} requiring each skill. Skills in too few jobs to trust are left out.`;
  const maxDelta = ok
    ? Math.max(1, ...data.risers.map((s) => Math.abs(deltaPts(s))), ...data.fallers.map((s) => Math.abs(deltaPts(s))))
    : 1;
  return (
    <section className="card related rising" aria-labelledby="rising-title">
      <div className="related-head rising-head">
        <div className="rising-head-row">
          <h2 id="rising-title">What’s rising in {place}</h2>
          {ok && (
            <p className="rising-meta">
              Last 4 weeks <span className="num">({data.current.open_jobs} jobs)</span> vs prior 4 weeks{" "}
              <span className="num">({data.previous.open_jobs})</span>{" "}
              <span className="info-tip" role="img" tabIndex={0} aria-label={method} data-tip={method} title={method}>
                <Info size={13} />
              </span>
            </p>
          )}
        </div>
        {!ok && <p><b>Not enough data yet.</b> {waiting(data, place, role)}</p>}
        {excluded && <p className="dim rising-excluded">{excluded}</p>}
      </div>
      {ok && (
        <div className="rising-cols">
          <Rows title="Rising" rows={data.risers} direction="rise" maxDelta={maxDelta} total={data.current.open_jobs} before={data.previous.open_jobs} onSelect={onSelect} />
          <Rows title="Falling" rows={data.fallers} direction="fall" maxDelta={maxDelta} total={data.current.open_jobs} before={data.previous.open_jobs} onSelect={onSelect} />
        </div>
      )}
    </section>
  );
}

export default function RisingSkills({ cities, family, place, role, refreshKey, onSelect }) {
  const [data, setData] = useState(null);
  const key = cities.join("|");
  useEffect(() => {
    let live = true;
    setData(null);
    // A failed request leaves the panel hidden rather than throwing unhandled (8 Dec).
    withRetry(() => api.risingSkills({ cities, families: family ? [family] : [] }))
      .then((r) => { if (live) setData(r); }, () => {});
    return () => { live = false; };
    // `key` stands in for `cities`: the array is rebuilt on every render of the page.
  }, [key, family, refreshKey]);
  return <RisingView data={data} place={place} role={role} onSelect={onSelect} />;
}
