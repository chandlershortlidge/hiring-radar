import { ALL_FAMILIES_LABEL, COMPARE_MAX, FAMILIES, PLACES, familyLabel } from "./format.js";
import { X } from "./icons.jsx";
import CityPicker from "./CityPicker.jsx";

// The band at the top of the page that says which market you are looking at (HIR-188):
// "[AI Engineer ▾] in [Berlin ▾]". It replaced the row of city tabs, which only worked
// while there were four places and one kind of job.
//
// Since HIR-671 the row also holds the filters, set from the profile ("· Junior + Mid ·
// English · More", passed in as `filters`), and the count on the right. A comparison is
// entered from the Compare cities tab, whose own top row picks the cities; "+ Compare
// with…" is gone from this row.
//
// `landing` is the first screen, before any city is chosen (HIR-474): the pickers sit in one
// search box with a "View jobs" button, which is the page's main action; a city pick there
// is a choice, not a move. Compare is a small link under the box. The dashboard keeps its
// own band, where the bar is a control above a chart rather than the subject of the page.
//
// The family side is a plain <select>: a short, flat list of six needs no search box,
// and the browser's own control is the most accessible thing available. The city side is
// a custom listbox because it needs search, country groups and job counts.
export default function QueryBar({
  place, family, counts, countsLabel, recent, compare, compareCities, landing,
  onPlace, onFamily, onViewJobs, onRequestCity, filters = null, right,
}) {
  const familyPick = (
    <>
      <label className="sr" htmlFor="qb-family">Job family</label>
      <select id="qb-family" className="qb-btn qb-sel" value={family || ""} onChange={(e) => onFamily(e.target.value || null)}>
        {FAMILIES.map((f) => <option key={f} value={f}>{familyLabel(f)}</option>)}
        <option value="">{ALL_FAMILIES_LABEL}</option>
      </select>
      <span className="qb-in">in</span>
    </>
  );

  // The home page's search box (HIR-474; Chandler, 1 Dec): each picker under a short label
  // that reads as one sentence, "Find a job as [family] in [city]", with View jobs beside
  // them. The compare link is gone from here; a comparison starts from a city page.
  // It keeps one shape whatever is picked (HIR-478): each picker is as wide as its longest
  // choice and the row never wraps; on a phone it stacks into three full-width rows.
  if (landing && !compare) {
    return (
      <div className="qbar landing">
        <div className="qbar-in">
          <div className="qb">
            <div className="qb-picks">
              <div className="qb-field">
                <label className="qb-lbl" htmlFor="qb-family">Find a job as</label>
                <select id="qb-family" className="qb-btn qb-sel" value={family || ""} onChange={(e) => onFamily(e.target.value || null)}>
                  {FAMILIES.map((f) => <option key={f} value={f}>{familyLabel(f)}</option>)}
                  <option value="">{ALL_FAMILIES_LABEL}</option>
                </select>
              </div>
              <div className="qb-field">
                <span className="qb-lbl">in</span>
                <CityPicker value={place} counts={counts} countsLabel={countsLabel} recent={recent} onPick={onPlace} onRequestCity={onRequestCity} steady />
              </div>
            </div>
            <button type="button" className="qb-go" onClick={onViewJobs}>View jobs →</button>
          </div>
        </div>
      </div>
    );
  }

  // A city page or a comparison: "[family] in [city] · [filters]", the count on the right.
  // The cities of a comparison are picked inside the Compare cities tab (HIR-671,
  // CompareCities below); here they are only named.
  return (
    <div className={`qbar${landing ? " landing" : ""}`}>
      <div className="qbar-in">
        <div className="qb">
          {familyPick}
          {compare
            ? <span className="qb-cities">{compareCities.join(" + ")}</span>
            : <CityPicker value={place} counts={counts} countsLabel={countsLabel} recent={recent} onPick={onPlace} onRequestCity={onRequestCity} />}
          {filters}
        </div>
        {right && <div className="qb-right">{right}</div>}
      </div>
    </div>
  );
}

// The top of the Compare cities tab (HIR-671): the compared cities in their series colours,
// each removable, and "+ add" for a third. Removing the second-to-last city ends the
// comparison (App.jsx removeCompare).
export function CompareCities({ cities, counts, countsLabel, recent, onAddCity, onRemoveCity, onRequestCity }) {
  const left = PLACES.filter((p) => !cities.includes(p.name));
  return (
    <div className="cmp-cities" role="group" aria-label="Comparison">
      {cities.map((c, i) => (
        <span key={c} className={`token col-${i}`}>
          {c}
          <button type="button" onClick={() => onRemoveCity(c)} aria-label={`Remove ${c} from the comparison`}><X size={12} /></button>
        </span>
      ))}
      {cities.length < COMPARE_MAX
        ? <CityPicker value={null} counts={counts} countsLabel={countsLabel} recent={recent} exclude={cities}
            placeholder="+ add a city" variant="add" disabled={!left.length}
            onPick={onAddCity} onRequestCity={onRequestCity} />
        : <button type="button" className="qb-add" disabled>+ add (max {COMPARE_MAX})</button>}
    </div>
  );
}
