import { useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import { Plus } from "./icons.jsx";
import { filterSkills } from "./skillMatch.js";

const MAX = 12;
const GUTTER = 16; // the page's side margin on a phone

// How far left of the chip the popover must start so its right edge stays GUTTER inside the
// screen, without pushing its left edge past the left gutter (HIR-872). 0 when it fits.
export function popShift(chipLeft, popWidth, screenWidth) {
  const over = chipLeft + popWidth - (screenWidth - GUTTER);
  if (over <= 0) return 0;
  return -Math.min(over, Math.max(0, chipLeft - GUTTER));
}

// "+ Add skill" at the end of the chip row, and the typeahead popover it opens. Before this
// the only ways into the AND filter were a ⇧/⌘-click on a chart bar and a related-skills
// row, neither of which says so until you already know.
//
// Two lists, one box. An empty query shows `suggestions`, which App sources and orders
// (the related-skills rows while a skill is selected, the chart's own rows before that);
// typing switches to the whole taxonomy through the shared matcher. Selected skills are
// dropped from both — the chip row already shows them. Adding keeps the popover open and
// clears the query, so the next suggestion list (recomputed from App's new request) is
// right there to add from.
//
// It owns no filter state: a pick calls `onAdd` and App's `skillIds` is the only thing that
// moves. No fetching here either.
//
// With "Required only" off the suggestions count jobs that list a skill as nice-to-have too,
// so the heading says "list", as the related-skills panel does (HIR-1117).
//
// It closes as the query row's filter menus do (HIR-797, HIR-1069): on a click elsewhere, on
// Escape, on the chip, and on its Done button. On a screen that cannot hover (a phone) a tap
// outside lands on a clear layer under the popover that only closes it: the tap used to go
// on to the job row behind, and open that job or archive it.
export default function AddSkillChip({ selected, suggestions, taxonomy, aliases, onAdd, requirement = "required" }) {
  const [open, setOpen] = useState(false);
  const [q, setQ] = useState("");
  const [cursor, setCursor] = useState(0);
  const box = useRef(null);
  const input = useRef(null);
  const pop = useRef(null);
  const chip = useRef(null);
  const [shift, setShift] = useState(0);

  // The popover hangs from the chip's left edge. A chip in the middle of a phone-width row
  // would push it off the right of the screen, so it moves left just enough to fit.
  //
  // HIR-1160: two things kept it off screen anyway. The screen is the root element's width:
  // on a phone the popover, laid out unshifted first, widens the page, and window.innerWidth
  // then reads that wider page, so the shift came out far too small. And it is placed again
  // after every render while open, not only on opening: a pick keeps it open while the new
  // chip moves the button along the row or wraps it to the next line, and a stale shift
  // pushed it off the right edge, or off the left one where nothing scrolls to it.
  const place = () => {
    if (!box.current || !pop.current) return;
    const chipLeft = box.current.getBoundingClientRect().left;
    const width = pop.current.getBoundingClientRect().width;
    const screen = document.documentElement.clientWidth || window.innerWidth;
    setShift(popShift(chipLeft, width, screen));
  };
  useLayoutEffect(() => { if (open) place(); else setShift(0); });
  useEffect(() => {
    if (!open) return;
    window.addEventListener("resize", place);
    return () => window.removeEventListener("resize", place);
  }, [open]);

  useEffect(() => { if (open) input.current?.focus(); }, [open]);
  useEffect(() => {
    if (!open) return;
    const away = (e) => { if (box.current && !box.current.contains(e.target)) setOpen(false); };
    document.addEventListener("mousedown", away);
    return () => document.removeEventListener("mousedown", away);
  }, [open]);

  const rows = useMemo(() => {
    const taken = new Set(selected);
    const base = q.trim() ? filterSkills(taxonomy, aliases, q) : suggestions;
    return base.filter((s) => !taken.has(s.skill_id)).slice(0, MAX);
  }, [q, suggestions, taxonomy, aliases, selected]);

  useEffect(() => { setCursor(0); }, [q, suggestions]);

  const close = () => { setOpen(false); setQ(""); setCursor(0); };
  const done = () => { close(); chip.current?.focus(); };
  const shut = (e) => { e.preventDefault(); e.stopPropagation(); close(); };
  const pick = (id) => { onAdd(id); setQ(""); setCursor(0); input.current?.focus(); };

  const onKeyDown = (e) => {
    if (e.key === "Escape") { e.preventDefault(); close(); return; }
    if (e.key === "ArrowDown") { e.preventDefault(); setCursor((n) => Math.min(n + 1, rows.length - 1)); return; }
    if (e.key === "ArrowUp") { e.preventDefault(); setCursor((n) => Math.max(n - 1, 0)); return; }
    if (e.key === "Enter") { e.preventDefault(); if (rows[cursor]) pick(rows[cursor].skill_id); }
  };

  return (
    <span className="add-skill" ref={box}>
      <button type="button" ref={chip} className="chip-add" aria-expanded={open} aria-haspopup="listbox"
        onClick={() => (open ? close() : setOpen(true))}>
        <Plus size={12} /> Add skill
      </button>
      {open && <div className="skill-back" aria-hidden="true" onClick={shut} />}
      {open && (
        <div className="skill-pop" ref={pop} style={shift ? { left: `${shift}px` } : undefined}>
          <label htmlFor="add-skill-q" className="sr">Find a skill to add to the filter</label>
          <input id="add-skill-q" ref={input} type="search" className="inp" placeholder="Find a skill (name or alias)"
            value={q} onChange={(e) => setQ(e.target.value)} onKeyDown={onKeyDown}
            role="combobox" aria-expanded aria-controls="add-skill-list" aria-autocomplete="list" />
          <div className="pop-note">{q.trim() ? `${rows.length} match${rows.length === 1 ? "" : "es"}`
            : selected.length ? `Skills these jobs also ${requirement === "all" ? "list" : "require"}` : "Most asked for"}</div>
          <ul id="add-skill-list" className="pop-list" role="listbox">
            {rows.map((s, n) => (
              <li key={s.skill_id} role="option" aria-selected={n === cursor}>
                <button type="button" className={`pop-row${n === cursor ? " on" : ""}`}
                  onMouseEnter={() => setCursor(n)} onClick={() => pick(s.skill_id)}>
                  <span className="name">{s.display}</span>
                  {s.note && <span className="share">{s.note}</span>}
                </button>
              </li>
            ))}
          </ul>
          {!rows.length && <div className="pop-empty">{q.trim() ? `No skill matches “${q.trim()}”.` : "Nothing left to suggest."}</div>}
          <div className="skill-pop-foot">
            <button type="button" className="btn qdone" onClick={done}>Done</button>
          </div>
        </div>
      )}
    </span>
  );
}
