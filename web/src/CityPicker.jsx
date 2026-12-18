import { useEffect, useMemo, useRef, useState } from "react";
import { ALL_GERMANY, PLACES, PLACE_GROUPS, placeBySlug, placeMatches } from "./format.js";
import { Search } from "./icons.jsx";

// The city half of the query bar: a button that opens a searchable list of every place
// (HIR-188). The list is grouped — the places you looked at recently first, then Germany,
// Remote and the United States — with each place's job count on the right, "All of
// Germany" at the end of the Germany group and a way to ask for a city we don't have.
//
// The counts are what the job list would hold in each place, with every filter on the page
// (HIR-833), and `countsLabel` says so above them ("ML Engineer jobs", "all jobs", "...
// matching your filters"; HIR-663).
//
// Places inside a group are ordered by job count, biggest first, so the busiest market in
// a country is the first one offered however long the list grows. The order is taken when
// the list opens and held while it is open (HIR-884): counts that arrive after it opened
// fill in beside their places without moving a row, and the highlight follows the place,
// not the row number, so Enter picks the city the visitor sees highlighted.
//
// Keyboard: the button opens the list and focus goes to the search box; up and down move
// the highlight and scroll the list just enough to keep it in view (the mouse never scrolls
// it), Enter picks it, Escape closes. Only a real mouse movement moves the highlight: when
// the list scrolls under a mouse resting on it, the browser reports the pointer entering
// the row now under it, and following that sent the arrow keys back to that row (HIR-1053).
// Clicking outside closes it too and, like Escape,
// forgets the typed text, so the next opening shows every place (HIR-975).
// On a touch screen (no hover) the keyboard hints are hidden and the esc key reads Close
// (HIR-659); a tap anywhere on a row picks that place.
//
// The same control is also how compare starts (HIR-191), via three props: `placeholder` is
// what the button reads with nothing chosen, `exclude` drops places already in the
// comparison (slugs or city names, whichever the caller has), and `variant="add"` draws it
// in a lighter weight while keeping the height, border and caret. Everything else — search,
// groups, counts, keyboard, ARIA — is shared, which is the point: there is one city list.
//
// `steady` (the home search box, HIR-478) keeps the button one width whatever is chosen:
// every place name sits in the same grid cell as the shown one, invisible, so the button is
// as wide as the longest name, and a city added to PLACES widens it on its own.
export default function CityPicker({
  value, counts, countsLabel = "jobs", recent, onPick, onRequestCity,
  placeholder = "Pick a city", exclude = [], variant, disabled = false, steady = false,
}) {
  const [open, setOpen] = useState(false);
  const [q, setQ] = useState("");
  // The highlighted row, as "group/slug"; null is the first row.
  const [atKey, setAtKey] = useState(null);
  // The counts the rows are ordered by: the ones in hand when the list opened.
  const [orderBy, setOrderBy] = useState(counts);
  const box = useRef(null);
  const input = useRef(null);
  const list = useRef(null);
  // Where the pointer last was over the list, so a row sliding under a still pointer (the
  // list scrolled) is told apart from the pointer moving onto it.
  const pointer = useRef(null);

  const chosen = placeBySlug(value);
  // `counts` is null until they arrive: "…" then, never a number from another question.
  // "All of Germany" is its own number, never the German cities added up: a job posted for
  // two of them is one job (HIR-833).
  const count = (p) => (counts ? counts[p.name] || 0 : null);
  const rank = (p) => (orderBy ? orderBy[p.name] || 0 : 0);

  // A caller may exclude by slug or by city name — compare mode holds names, the single
  // query bar holds the slug it is already on — so both count as a match.
  const hidden = exclude.join("\u0000");
  const shown = (p) => !exclude.includes(p.slug) && !exclude.includes(p.name);

  // The groups, as drawn: Recent (only when there is something to recall and nothing
  // typed), then every country group with its places sorted by job count.
  const groups = useMemo(() => {
    const match = (p) => placeMatches(p, q) && shown(p);
    const out = [];
    const recentPlaces = recent.map(placeBySlug).filter(Boolean).filter(match);
    if (!q.trim() && recentPlaces.length) out.push({ name: "Recent", places: recentPlaces });
    for (const g of PLACE_GROUPS) {
      const places = PLACES.filter((p) => p.group === g && match(p)).sort((a, b) => rank(b) - rank(a));
      // "All of Germany" sits at the end of its group whenever that group has anything in
      // it, so it is offered even when the typed text only matched a city under it.
      if (g === "Germany" && shown(ALL_GERMANY) && (places.length || placeMatches(ALL_GERMANY, q))) places.push(ALL_GERMANY);
      if (places.length) out.push({ name: g, places });
    }
    return out;
  }, [q, recent, orderBy, hidden]);

  // One flat list in drawn order, so the arrow keys walk the list the eye sees.
  const flat = useMemo(() => groups.flatMap((g) => g.places.map((p) => ({ group: g.name, place: p, key: `${g.name}/${p.slug}` }))), [groups]);
  const at = Math.max(0, flat.findIndex((f) => f.key === atKey));
  const setAt = (i) => setAtKey(flat[i]?.key ?? null);
  useEffect(() => { setAtKey(null); }, [q]);
  useEffect(() => { if (open) input.current?.focus(); }, [open]);
  useEffect(() => {
    if (!open) return;
    const away = (e) => { if (box.current && !box.current.contains(e.target)) close(); };
    document.addEventListener("mousedown", away);
    return () => document.removeEventListener("mousedown", away);
  }, [open]);

  const openList = () => { setOrderBy(counts); setAtKey(null); pointer.current = null; setOpen(true); };
  const close = () => { setOpen(false); setQ(""); };
  const pick = (p) => { close(); onPick(p.slug); };

  const optId = (f) => `city-opt-${f.group}-${f.place.slug}`;
  // A keyboard move only: the row is already drawn, so it is scrolled to before the
  // highlight lands on it. Hovering calls setAt directly and never scrolls.
  // The mouse moves the highlight only when the pointer itself moved: a mouse event at the
  // spot of the last one is the browser re-reporting a still pointer after a scroll.
  const hover = (i, e) => {
    const was = pointer.current;
    pointer.current = { x: e.screenX, y: e.screenY };
    if (was && was.x === e.screenX && was.y === e.screenY) return;
    if (i !== at) setAt(i);
  };
  const moveTo = (i) => {
    setAt(i);
    const id = flat[i] && optId(flat[i]);
    const row = id && [...(list.current?.querySelectorAll('[role="option"]') ?? [])].find((el) => el.id === id);
    row?.scrollIntoView?.({ block: "nearest" });
  };

  const onKey = (e) => {
    if (e.key === "Escape") { e.preventDefault(); close(); return; }
    if (e.key === "ArrowDown") { e.preventDefault(); moveTo(Math.min(flat.length - 1, at + 1)); return; }
    if (e.key === "ArrowUp") { e.preventDefault(); moveTo(Math.max(0, at - 1)); return; }
    if (e.key === "Enter" && flat[at]) { e.preventDefault(); pick(flat[at].place); }
  };

  return (
    <div className="picker" ref={box}>
      <button type="button" className={`qb-btn${variant ? ` ${variant}` : ""}`} disabled={disabled}
        aria-haspopup="listbox" aria-expanded={open}
        onClick={() => (open ? close() : openList())}>
        {steady ? (
          <span className="qb-steady">
            <span>{chosen ? chosen.name : placeholder}</span>
            {[placeholder, ...PLACES.map((p) => p.name), ALL_GERMANY.name].map((n) => <span key={n} className="qb-sizer" aria-hidden="true">{n}</span>)}
          </span>
        ) : (chosen ? chosen.name : placeholder)}<span className="caret" aria-hidden="true">▾</span>
      </button>
      {open && (
        <div className="pop" role="dialog" aria-label="Choose a city">
          <div className="pop-search">
            <Search />
            <input ref={input} className="inp" type="text" value={q} placeholder="Search city or country…"
              onChange={(e) => setQ(e.target.value)} onKeyDown={onKey} aria-label="Search city or country"
              aria-controls="city-listbox" aria-activedescendant={flat[at] ? optId(flat[at]) : undefined} />
            <button type="button" className="btn ghost esc" onClick={close} aria-label="Close"><span className="kbd-only">esc</span><span className="touch-only">Close</span></button>
          </div>
          <div className="pop-list" ref={list} id="city-listbox" role="listbox" aria-label="Cities" tabIndex={-1}>
            <div className="pop-cols"><span>{countsLabel}</span></div>
            {flat.length === 0 && <p className="empty">No city matches “{q}”.</p>}
            {groups.map((g) => (
              <div key={g.name} className="pop-group">
                <div className="pop-head">{g.name}</div>
                {g.places.map((p) => {
                  const i = flat.findIndex((f) => f.group === g.name && f.place.slug === p.slug);
                  return (
                    <div key={p.slug} id={`city-opt-${g.name}-${p.slug}`} role="option"
                      aria-selected={p.slug === value}
                      className={`pop-opt${i === at ? " at" : ""}${p.slug === value ? " on" : ""}`}
                      onMouseMove={(e) => hover(i, e)} onClick={() => pick(p)}>
                      <span className="nm">{p.name}{p.slug === value && <b aria-hidden="true"> ✓</b>}</span>
                      <span className="n">{count(p) ?? "…"}</span>
                    </div>
                  );
                })}
              </div>
            ))}
          </div>
          <div className="pop-foot">
            <span className="dim kbd-only">↑↓ to move · ↵ to select</span>
            <button type="button" className="btn ghost" onClick={() => { close(); onRequestCity(); }}>Don’t see your city? Request it</button>
          </div>
        </div>
      )}
    </div>
  );
}
