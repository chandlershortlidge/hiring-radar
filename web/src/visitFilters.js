// The city page's filters, as the profile sets them and a visit changes them (HIR-671,
// spec §7). Everything the page filters jobs by starts from the profile; the query row
// shows those choices and lets the visitor loosen them for one visit. A change never
// writes to the profile.
//
// Does: say which filter values a profile sets, keep the visitor's changes for this visit
// (sessionStorage: it survives a move to another city or tab and a reload, and is gone in
// a new tab), and word the chips. The next time the site's main address is opened, the
// last search brings them back (lastSearch.js, HIR-793); a link to a page never does.
// Does NOT: put filters in the page address (it carries city, role and tab only), or
// touch city, job family, the selected skills, the company/title search or "Required
// only", which are not menus of the query row.
import { DEGREE_FILTERS, GERMAN_FILTERS, PRODUCTION_FILTERS, SENIORITIES, SENIORITY_UNSTATED, cap } from "./format.js";
import { speaksGerman } from "./profile.js";

// The filters the query row's menus set.
export const MENU_KEYS = ["seniorities", "german", "degree", "production", "window", "text"];
// The ones behind "More".
export const MORE_KEYS = ["degree", "production", "window", "text"];
const VISIT_KEY = "hiring-radar.filters.visit";

export const menusOf = (f) => Object.fromEntries(MENU_KEYS.map((k) => [k, f[k]]));

// The menus' values a profile sets, over `defaults` (App's DEFAULT). Seniority: the
// profile's levels, plus the jobs that name no level, which a level never rules out
// (profile.js `fails`). Language: German on the profile shows the jobs that require it,
// otherwise they are hidden; the reader recognises no other required language yet.
// Degree, production experience, time window and the posting text never come from the
// profile. No profile: the defaults, every job.
export function profileFilters(profile, defaults) {
  const base = menusOf(defaults);
  if (!profile) return base;
  const levels = SENIORITIES.filter((l) => (profile.seniority || []).includes(l));
  return {
    ...base,
    seniorities: levels.length ? [...levels, SENIORITY_UNSTATED] : [],
    german: speaksGerman(profile) ? "any" : "not_required",
  };
}

export const sameList = (a = [], b = []) => a.length === b.length && a.every((x) => b.includes(x));
export const sameMenus = (a, b) => MENU_KEYS.every((k) => (k === "seniorities" ? sameList(a[k], b[k]) : a[k] === b[k]));

// Which menus follow a profile that changed from `before` to `after` (both from
// profileFilters), and to what (HIR-790). A menu still on the old profile's value follows
// the new one; a menu the visitor set by hand stays as they set it, so adding a profile
// never turns "No German required" back off or widens "Junior". Returns the patch to
// apply: only the menus that move, empty when none does.
export function followProfile(current, before, after) {
  const same = (k, a, b) => (k === "seniorities" ? sameList(a, b) : a === b);
  return Object.fromEntries(MENU_KEYS
    .filter((k) => same(k, current[k], before[k]) && !same(k, after[k], before[k]))
    .map((k) => [k, after[k]]));
}

// A stored value the server would refuse is dropped for the profile's own (`base`), so a
// changed option list can never leave the page asking for jobs it cannot have.
export function cleanMenus(menus, base, windowKeys) {
  const out = { ...base };
  if (Array.isArray(menus.seniorities)) out.seniorities = menus.seniorities.filter((s) => SENIORITIES.includes(s) || s === SENIORITY_UNSTATED);
  if (menus.german in GERMAN_FILTERS) out.german = menus.german;
  if (menus.degree in DEGREE_FILTERS) out.degree = menus.degree;
  if (menus.production in PRODUCTION_FILTERS) out.production = menus.production;
  if (windowKeys.includes(menus.window)) out.window = menus.window;
  if (typeof menus.text === "string") out.text = menus.text;
  return out;
}

// This visit's menus, or null when there are none or they were set over another profile
// (`base`, from profileFilters): a profile saved since then starts the page over from it.
// `windowKeys`: the time windows the page offers (App.jsx WINDOWS).
export function readVisit(base, windowKeys = []) {
  try {
    const v = JSON.parse(sessionStorage.getItem(VISIT_KEY));
    if (v && v.from && v.menus && sameMenus(v.from, base)) return cleanMenus(v.menus, base, windowKeys);
  } catch {}
  return null;
}

export function writeVisit(base, menus) {
  try { sessionStorage.setItem(VISIT_KEY, JSON.stringify({ from: base, menus: menusOf(menus) })); } catch {}
}

// Seniority: the levels that are on, in menu order ("Junior + Mid"). "Not stated" rides
// along with levels unnamed, because a level never rules out a job that names none; it is
// named only when it is all that is on.
export function seniorityLabel(on = []) {
  const levels = SENIORITIES.filter((l) => on.includes(l));
  if (levels.length) return levels.map(cap).join(" + ");
  return on.includes(SENIORITY_UNSTATED) ? "Level not stated" : "Any level";
}

// One click in the seniority menu. Every option on is the same as none: "Any level".
export function toggleLevel(on = [], level) {
  const next = on.includes(level) ? on.filter((x) => x !== level) : [...on, level];
  return next.length === SENIORITIES.length + 1 ? [] : next;
}

// What each German choice reads where no label sits beside it (the list's chips).
export const germanLabel = (key) => (key === "any" ? "Any German" : `German: ${GERMAN_FILTERS[key].toLowerCase()}`);

// Language: the profile's languages while the menu is as the profile set it ("English,
// German"); otherwise what the menu does.
export function languageLabel(german, profile, fromProfile) {
  const langs = (profile?.languages || []).filter(Boolean);
  if (fromProfile && langs.length) return langs.join(", ");
  if (german === "any") return "Any language";
  if (german === "not_required") return "No German required";
  return germanLabel(german);
}

// How many of the "More" filters are set away from `defaults`.
export const moreOn = (f, defaults) => MORE_KEYS.filter((k) => (k === "text" ? Boolean((f.text || "").trim()) : f[k] !== defaults[k])).length;
