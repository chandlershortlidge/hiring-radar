// Saved jobs (HIR-99). The ids live in this browser (localStorage, a key alongside the
// profile's). Signed out, the server never learns which jobs are saved and stores nothing;
// signed in, each star click is also sent to the account and the account's list is written
// back here (HIR-563, accountSync.js, account.js). Either way the
// Saved view fetches each saved job by its public id, the same request any visitor makes.
//
// Also the pure logic the Saved view runs on: `sortJobs` reorders an already-fetched set
// the way the server would (so the Saved view honours the current sort without sending
// the ids anywhere), and `copyLines` is the clipboard export. Neither fetches, stores,
// nor filters: a saved job that has closed, or dropped out of every server filter, still
// sorts and exports like any other — the saved list never silently shrinks.
//
// What this file does NOT do: application status (applied / interviewing — Dossier's job,
// HIR-11/HIR-15), notes, or talk to the account itself (accountSync.js does).
import { useCallback, useEffect, useRef, useState } from "react";
import { orderByMatch } from "./profile.js";
import { SYNCED, pushSaved } from "./accountSync.js";

const KEY = "hiring-radar.saved.v1";

// The stored shape is a plain array of job ids. Anything else — garbage, an old shape,
// storage that throws in private modes — reads as "nothing saved", never as a crash.
export function loadSaved() {
  try {
    const ids = JSON.parse(localStorage.getItem(KEY) || "[]");
    return Array.isArray(ids) ? ids.filter((n) => Number.isInteger(n)) : [];
  } catch { return []; }
}

export function saveSaved(ids) {
  try { localStorage.setItem(KEY, JSON.stringify(ids)); } catch {}
}

// One star click: saved becomes unsaved and back. Pure; returns a new array, newest save last.
export const toggleId = (ids, id) => (ids.includes(id) ? ids.filter((x) => x !== id) : [...ids, id]);

export function useSaved() {
  const [ids, setState] = useState(loadSaved);
  // The list as this hook last knew it, so a click is worked out once, outside React's
  // updater (which may run twice), and the account is told exactly once.
  const current = useRef(ids);
  const setIds = useCallback((next) => { current.current = next; setState(next); }, []);
  const toggle = useCallback((id) => {
    const next = toggleId(current.current, id);
    saveSaved(next);
    setIds(next);
    pushSaved(id, next.includes(id));
  }, [setIds]);
  // Another tab starring a job updates this one, same as the profile; so does the account's
  // list being written here after a sign-in.
  useEffect(() => {
    const onStorage = (e) => { if (e.key === KEY) setIds(loadSaved()); };
    const onSynced = () => setIds(loadSaved());
    window.addEventListener("storage", onStorage);
    window.addEventListener(SYNCED, onSynced);
    return () => { window.removeEventListener("storage", onStorage); window.removeEventListener(SYNCED, onSynced); };
  }, [setIds]);
  return [ids, toggle];
}

// --- the Saved view's pure logic ---------------------------------------------------------

// The server's SORTS (app/queries.py), re-spoken in the browser: the Saved view has the
// whole (small) set in hand, so it sorts locally instead of telling the server which jobs
// to order. "Best fit" reuses rankJobs over a newest-first base, exactly what the main
// list does (since HIR-604 the spec's Best match order, profile.js orderByMatch), so both
// views rank identically. One difference, on purpose: the main list leaves out jobs not
// seen listed for a week (HIR-569); this view ranks every saved job whatever its age,
// because the visitor saved them on purpose.
const COMPARE = {
  newest: (a, b) => b.first_seen.localeCompare(a.first_seen) || b.id - a.id,
  oldest: (a, b) => a.first_seen.localeCompare(b.first_seen) || a.id - b.id,
  reposts: (a, b) => b.repost_count - a.repost_count || b.first_seen.localeCompare(a.first_seen),
  company: (a, b) => a.company.toLowerCase().localeCompare(b.company.toLowerCase()) || b.first_seen.localeCompare(a.first_seen),
};

export function sortJobs(jobs, sort, profile = null, demand = null) {
  const newest = [...jobs].sort(COMPARE.newest);
  if (sort === "fit") {
    if (!profile) return newest;
    // A saved posting the model has not read yet has nothing to score (HIR-486): it sits
    // with the jobs that have no match pill, at the end, newest first, with its mark.
    return orderByMatch(profile, newest, demand);
  }
  return COMPARE[sort] ? [...jobs].sort(COMPARE[sort]) : newest;
}

// The handoff to Dossier or a spreadsheet until HIR-15: one line per job,
// `company — title — url`, in the order given. A job with no stored URL (a screenshot or
// pasted posting) keeps its line, just without the third part.
export const jobUrl = (job) => (job.sources || []).find((s) => s.url)?.url || "";
export const copyLines = (jobs) => jobs.map((j) => [j.company, j.title, jobUrl(j)].filter(Boolean).join(" — ")).join("\n");
