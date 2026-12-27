import { useEffect, useRef, useState } from "react";
import { DEGREE_FILTERS, DEGREE_NOTE, EXTRA_FILTER_NAMES, PRODUCTION_FILTERS, PRODUCTION_NOTE, SENIORITIES, SENIORITY_UNSTATED, cap } from "./format.js";
import { Info, Search } from "./icons.jsx";
import { cannotHover } from "./touch.js";
import { languageLabel, moreOn, profileFilters, sameList, sameMenus, seniorityLabel, toggleLevel } from "./visitFilters.js";

// The query row's filters (HIR-671, spec §7): "Junior + Mid ▾ · English, German ▾ · More ▾"
// after "AI Engineer in Berlin", the same on Jobs, Skill demand and Compare. They replaced
// the pill row over the chart and the job list's "Advanced filters" button.
//
// A chip is filled plum while it holds what the profile set, outlined plum when the
// visitor changed it, plain when it filters nothing. Each menu applies a pick at once,
// shows how many jobs each option keeps (`counts`, from /api/jobs/counts, null while it
// loads), and ends with "Not saved to your profile · Reset to my profile". A change is
// remembered with the last search (HIR-793), so "This visit only" no longer held.

function InfoTip({ text }) {
  return (
    <span className="info-tip" role="img" tabIndex={0} aria-label={text} title={text} data-tip={text}>
      <Info size={13} />
    </span>
  );
}

// One chip and its menu. Closes on a click elsewhere, on Escape, as the city picker does,
// and on its Done button (HIR-797: on a phone there was no way out but a key a phone does
// not have). On a screen that cannot hover (a phone), a pick closes a `closeOnPick` menu,
// and a tap outside lands on a clear layer under the menu that only closes it: the tap
// used to go on to whatever was behind, and set a skill filter nobody asked for.
function Menu({ label, name, state, children, footer, closeOnPick = false }) {
  const [open, setOpen] = useState(false);
  const box = useRef(null);
  const chipRef = useRef(null);
  useEffect(() => {
    if (!open) return undefined;
    const away = (e) => { if (box.current && !box.current.contains(e.target)) setOpen(false); };
    const esc = (e) => { if (e.key === "Escape") setOpen(false); };
    document.addEventListener("mousedown", away);
    document.addEventListener("keydown", esc);
    return () => { document.removeEventListener("mousedown", away); document.removeEventListener("keydown", esc); };
  }, [open]);
  // A pick that closes the menu hands focus back to its chip, as Done does (HIR-1051): the
  // option it was on is gone, and focus fell to the page's start.
  const picked = (e) => {
    if (closeOnPick && cannotHover() && e.target.closest(".qopt")) { setOpen(false); chipRef.current?.focus(); }
  };
  const done = () => { setOpen(false); chipRef.current?.focus(); };
  const shut = (e) => { e.preventDefault(); e.stopPropagation(); setOpen(false); };
  return (
    <div className="qmenu" ref={box}>
      <button type="button" ref={chipRef} className={`qchip${state ? ` ${state}` : ""}`} aria-haspopup="true" aria-expanded={open}
        aria-label={`${name}: ${label}`} onClick={() => setOpen((v) => !v)}>
        {label}<span className="caret" aria-hidden="true">▾</span>
      </button>
      {open && <div className="qmenu-back" aria-hidden="true" onClick={shut} />}
      {open && (
        <div className="qmenu-pop" role="group" aria-label={name} onClick={picked}>
          {children}
          <div className="qmenu-foot">
            {footer}
            <button type="button" className="btn qdone" onClick={done}>Done</button>
          </div>
        </div>
      )}
    </div>
  );
}

// One option: its words, ticked when on, and how many jobs it keeps.
function Option({ on, onPick, children, n }) {
  return (
    <button type="button" className="qopt" aria-pressed={on} onClick={onPick}>
      <span className="box" aria-hidden="true">{on ? "✓" : ""}</span>
      <span className="t">{children}</span>
      <span className="n mono">{n ?? "…"}</span>
    </button>
  );
}

// The posting-text search, moved here from "Advanced filters" (HIR-189 → HIR-671). Writes
// `text` a quarter-second after the last key; a reset from outside empties the box.
// Closing the menu removes the box, so whatever is still waiting is written then
// (HIR-857): typing a word and pressing Escape at once used to drop it.
// `resets` counts "Reset to my profile" clicks (HIR-1163): a reset that leaves `text` as
// it was ("" before and after) did not empty the box, and the waiting word was written.
function PostingText({ text = "", set, resets = 0 }) {
  const [draft, setDraft] = useState(text);
  const latest = useRef({});
  latest.current = { draft, text: text || "", set };
  useEffect(() => { setDraft(text || ""); }, [text, resets]);
  useEffect(() => {
    const t = setTimeout(() => { if (draft !== (text || "")) set({ text: draft }); }, 250); // guardrail: allow HR003: search input debounce timer
    return () => clearTimeout(t);
  }, [draft]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => () => {
    const { draft: d, text: t, set: s } = latest.current;
    if (d !== t) s({ text: d });
  }, []);
  return (
    <div className="qmore-text">
      <label htmlFor="jd">Words in posting (matches all)</label>
      <div className="search"><Search /><input id="jd" type="search" className="inp" placeholder="e.g. kubernetes terraform"
        value={draft} onChange={(e) => setDraft(e.target.value)} /></div>
    </div>
  );
}

export default function QueryFilters({ filters, set, defaults, windows, profile, counts }) {
  const mine = profileFilters(profile, defaults);
  const opt = counts?.options || {};
  const [resets, setResets] = useState(0);
  const reset = () => { setResets((n) => n + 1); set(mine); };
  const footer = (
    <span className="qmenu-note">
      <span className="dim">Not saved to your profile</span>
      {profile
        ? <> · <button type="button" className="link" onClick={reset} disabled={sameMenus(filters, mine)}>Reset to my profile</button></>
        : null}
    </span>
  );

  // Filled when the chip holds the profile's own value, and that value filters something.
  const state = (fromProfile, changed) => (fromProfile ? "mine" : changed ? "on" : "");
  const senMine = Boolean(profile) && mine.seniorities.length > 0 && sameList(filters.seniorities, mine.seniorities);
  const senState = state(senMine, filters.seniorities.length > 0);
  const deState = filters.german !== defaults.german ? "on" : "";
  const more = moreOn(filters, defaults);
  const levels = [...SENIORITIES, SENIORITY_UNSTATED];

  return (
    <div className="qfilters" role="group" aria-label="Filters">
      <span className="qsep" aria-hidden="true">·</span>
      <Menu name="Seniority" label={seniorityLabel(filters.seniorities)} state={senState} footer={footer} closeOnPick>
        <div className="qmenu-head">
          <span>Level</span>
          <InfoTip text="Each number is the jobs at that level alone." />
        </div>
        {levels.map((l) => (
          <Option key={l} on={filters.seniorities.includes(l)} n={opt.seniorities?.[l]}
            onPick={() => set({ seniorities: toggleLevel(filters.seniorities, l) })}>
            {l === SENIORITY_UNSTATED ? "Not stated" : cap(l)}
          </Option>
        ))}
      </Menu>
      <span className="qsep" aria-hidden="true">·</span>
      <Menu name="Language" label={languageLabel(filters.german)} state={deState} footer={footer} closeOnPick>
        <div className="qmenu-head">
          <span>Language</span>
          <InfoTip text="German is the only language we read as required today; others hide nothing." />
        </div>
        <Option on={filters.german === "any"} n={opt.german?.any} onPick={() => set({ german: "any" })}>Show jobs that require German</Option>
        <Option on={filters.german === "not_required"} n={opt.german?.not_required} onPick={() => set({ german: "not_required" })}>Hide jobs that require German</Option>
      </Menu>
      <span className="qsep" aria-hidden="true">·</span>
      <Menu name="More filters" label={more ? `More · ${more}` : "More"} state={more ? "on" : ""} footer={footer}>
        <div className="qmore">
          <fieldset><legend>{EXTRA_FILTER_NAMES.degree}</legend><InfoTip text={DEGREE_NOTE} />
            {Object.entries(DEGREE_FILTERS).map(([k, v]) => (
              <Option key={k} on={filters.degree === k} n={opt.degree?.[k]} onPick={() => set({ degree: k })}>{v}</Option>
            ))}
          </fieldset>
          <fieldset><legend>{EXTRA_FILTER_NAMES.production}</legend><InfoTip text={PRODUCTION_NOTE} />
            {Object.entries(PRODUCTION_FILTERS).map(([k, v]) => (
              <Option key={k} on={filters.production === k} n={opt.production?.[k]} onPick={() => set({ production: k })}>{v}</Option>
            ))}
          </fieldset>
          <fieldset><legend>{EXTRA_FILTER_NAMES.window}</legend>
            {Object.entries(windows).map(([k, v]) => (
              <Option key={k} on={filters.window === k} n={opt.window?.[k]} onPick={() => set({ window: k })}>{v}</Option>
            ))}
          </fieldset>
          <PostingText text={filters.text} set={set} resets={resets} />
        </div>
      </Menu>
    </div>
  );
}

// The right end of the query row: "98 of 143 jobs · show all", or "143 jobs" and, without a
// profile, the way to add one. `filtered`: a menu is set away from every job.
export function JobCount({ counts, filtered, profile, onShowAll, onAddProfile }) {
  if (typeof counts?.total !== "number" || typeof counts?.all !== "number") {
    return <span className="qcount" aria-hidden="true"><span className="skel skel-inline" style={{ width: 64, height: 13 }} /></span>;
  }
  if (filtered) {
    if (counts.total > counts.all) {
      return (
        <span className="qcount">
          <b>{counts.total} {counts.total === 1 ? "job" : "jobs"}</b> · <button type="button" className="link" onClick={onShowAll}>show open</button>
        </span>
      );
    }
    return (
      <span className="qcount">
        <b>{counts.total} of {counts.all} {counts.all === 1 ? "job" : "jobs"}</b> · <button type="button" className="link" onClick={onShowAll}>show all</button>
      </span>
    );
  }
  return (
    <span className="qcount">
      <b>{counts.all} {counts.all === 1 ? "job" : "jobs"}</b>
      {!profile && <> · <button type="button" className="link" onClick={onAddProfile}>Add your profile to see only jobs that fit</button></>}
    </span>
  );
}
