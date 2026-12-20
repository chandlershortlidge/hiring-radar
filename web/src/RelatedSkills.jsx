import { listAnd } from "./format.js";
import { Info, Plus } from "./icons.jsx";

// What the jobs requiring every selected skill also require. The server does every bit of
// the arithmetic — share, the baseline it is held against, lift (which picks the ten rows
// but is never shown), the under-5-jobs cutoff, the order they arrive in — so this fetches
// those rows and draws them in that order. Clicking a row adds that skill to the selection.
//
// With several skills selected the list prunes fast, because a row now has to appear in at
// least MIN_CO_JOBS of the jobs requiring *all* of them. The two empty answers read
// differently and the server tells them apart with selected_count: 0 means no job requires
// all of these, above 0 means some do but no other skill passes both cut-offs.
// With a single skill an empty list stays silent, as it did before the panel took a set.
//
// The rows arrive as a prop: App makes the one request, because the add-skill popover in the
// chip row (HIR-79) suggests the same rows in the same order and must not ask for them again.
//
// On the Market tab (`market`, HIR-605) the panel always has a place beside the chart: it
// says when its rows are loading or could not load, and with nothing selected it shows the
// top skill as an example (`example`) and says so.
//
// The explanation is one line; how the rows are chosen sits behind an info icon (HIR-80).
const MIN_CO_JOBS = 5;   // queries.MIN_CO_JOBS, stated in the description below
const CEILING_PCT = 75;  // queries.BASELINE_CEILING, stated in the method note
export const METHOD = "These skills show up more often in these jobs than across all jobs in view."
  + ` Left out: skills in fewer than ${MIN_CO_JOBS} of these jobs, and skills in more than`
  + ` ${CEILING_PCT}% of all jobs, which say nothing about these ones.`;

// The panel's sentence when it has no rows. Every branch says "the chart counts", never "in
// view": the job list beside it also counts jobs that may have closed, so "no job in view"
// could sit next to "1 job" there (HIR-1164). One job, or one matching job, reads singular.
function emptySentence({ selected_count: sel, total }, what, verb, verbOne) {
  const nothing = ", so there is nothing to compare.";
  if (sel === 0) {
    if (total === 0) return `No job the chart counts ${verbOne} ${what}${nothing}`;
    if (total === 1) return `The one job the chart counts does not ${verb} ${what}${nothing}`;
    return `None of the ${total} jobs the chart counts ${verb} ${what}${nothing}`;
  }
  // With one matching job no other skill can reach the 5-job cut-off, so only that is named.
  if (sel === 1) {
    const subject = total === 1 ? "The one job the chart counts" : `1 of the ${total} jobs the chart counts`;
    return `${subject} ${verbOne} ${what}: nothing else it asks for can stand out,`
      + ` as a skill needs at least ${MIN_CO_JOBS} such jobs to show here.`;
  }
  // An empty list can also mean the only recurring skills are the very common ones
  // the server sets aside, so the sentence names both cut-offs (HIR-1059).
  return `${sel} of the ${total} jobs the chart counts ${verb} ${what}:`
    + ` nothing else they ask for stands out, as every other skill is in fewer than ${MIN_CO_JOBS} of them`
    + ` or in more than ${CEILING_PCT}% of all jobs.`;
}

export default function RelatedSkills({ filters, skillNames, onAdd, data, market = false, example = false, failed = false }) {
  const several = filters.skillIds.length > 1;
  if (!filters.skillIds.length) return null;
  const names = listAnd(skillNames);
  // Every count in this panel is over the chart's jobs, which can be fewer than the job list
  // beside it counts (that one includes jobs that may have closed), so each sentence names
  // which jobs it counts, the rare-skill ones too (HIR-882). "Together" only means something
  // with two skills or more.
  const together = several ? " together" : "";
  // With "Required only" off the server counts jobs that list a skill as nice-to-have too,
  // so the panel says "list", as the line above the chart does (HIR-1059).
  const listed = filters.requirement === "all";
  const verb = listed ? "list" : "require";
  const verbOne = listed ? "lists" : "requires";
  const heading = `Jobs ${listed ? "listing" : "requiring"} ${names} also ${verb}`;
  if (!data) {
    return market ? (
      <section className="card related" aria-labelledby="related-title">
        <div className="related-head"><h2 id="related-title">{heading}</h2>
          <p role={failed ? "alert" : "status"}>{failed ? "This list could not be loaded." : "Loading…"}</p></div>
      </section>
    ) : null;
  }
  if (!data.skills.length && !several && !market) return null;

  return (
    <section className="card related" aria-labelledby="related-title">
      <div className="related-head">
        <h2 id="related-title">{heading}</h2>
        {example && <p><b>An example, using the top skill.</b> Click a bar to choose your own.</p>}
        {data.skills.length > 0 ? (
          <p>
            {data.selected_count} of the {data.total} jobs the chart counts {verb} {names}. Click a skill to add it.{" "}
            <span className="info-tip" role="img" tabIndex={0} aria-label={METHOD} title={METHOD}><Info size={14} /></span>
          </p>
        ) : (
          <p>{emptySentence(data, `${names}${together}`, verb, verbOne)}</p>
        )}
      </div>
      {data.skills.length > 0 && (
        <ul className="related-list">
          {data.skills.map((s) => (
            <li key={s.skill_id}>
              <button type="button" className="related-row" onClick={() => onAdd(s.skill_id)}
                aria-label={`Add ${s.display} to the skill filter`} title={`Also ${verb} ${s.display}`}>
                <span className="name">{s.display}</span>
                <span className="share">{Math.round(s.pct)}% <span className="dim">· vs {Math.round(s.base_pct)}% of all jobs</span>
                  <span className="plus" aria-hidden="true"><Plus size={12} /></span></span>
              </button>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
