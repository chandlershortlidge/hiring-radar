// Saved jobs (HIR-99). The ids live in this browser (localStorage, a key alongside the
// profile's). Signed out, the server never learns which jobs are saved and stores nothing;
// signed in, each star click is also sent to the account and the account's list is written
// back here (HIR-563, accountSync.js, account.js). Either way the
// Saved view fetches the saved jobs by their public ids, in one request any visitor can
// make (HIR-869).
//
// Also the pure logic the Saved view runs on: `sortJobs` reorders an already-fetched set
// the way the server would (so the Saved view honours the current sort without sending
// the ids anywhere), and `copyLines` is the clipboard export. Neither fetches, stores,
// nor filters: a saved job that has closed, or dropped out of every server filter, still
// sorts and exports like any other — the saved list never silently shrinks.
//
// Archived jobs (HIR-740) live the same way, under their own key: the jobs a visitor
// cleared out of their list. Since HIR-788 anyone can archive, signed in or not; the first
// sign-in brings them into the account, and signing out clears them from this browser
// (account.js), as it does saved jobs. A job
// is never both saved and archived: archiving takes it out of Saved, saving takes it out of
// Archived, here and on the account alike.
//
// What this file does NOT do: application status (applied / interviewing — Dossier's job,
// HIR-11/HIR-15), notes, or talk to the account itself (accountSync.js does).
import { useCallback, useEffect, useRef, useState } from "react";
import { orderByMatch } from "./profile.js";
import { SYNCED, pushArchived, pushSaved } from "./accountSync.js";

const KEY = "hiring-radar.saved.v1";
const ARCHIVED_KEY = "hiring-radar.archived.v1";
// Fired on window when this page changed one list because of the other (an archive took a
// job out of Saved), so every useSaved and useArchived on the page reads both again.
const LISTS_CHANGED = "hiring-radar:lists-changed";

// The stored shape is a plain array of job ids. Anything else — garbage, an old shape,
// storage that throws in private modes — reads as "nothing saved", never as a crash.
function readIds(key) {
  try {
    const ids = JSON.parse(localStorage.getItem(key) || "[]");
    return Array.isArray(ids) ? ids.filter((n) => Number.isInteger(n)) : [];
  } catch { return []; }
}
function writeIds(key, ids) {
  try { localStorage.setItem(key, JSON.stringify(ids)); } catch {}
}

export const loadSaved = () => readIds(KEY);
export const saveSaved = (ids) => writeIds(KEY, ids);
export const loadArchived = () => readIds(ARCHIVED_KEY);
export const saveArchived = (ids) => writeIds(ARCHIVED_KEY, ids);
const listsChanged = () => { try { window.dispatchEvent(new Event(LISTS_CHANGED)); } catch {} };

// Archive one job: it joins the archived list (newest last) and leaves Saved. Pure; returns
// both lists and whether it had been saved, so an Undo can put the save back.
export function archiveId(lists, id) {
  return {
    saved: lists.saved.filter((x) => x !== id),
    archived: lists.archived.includes(id) ? lists.archived : [...lists.archived, id],
    wasSaved: lists.saved.includes(id),
  };
}

// A list kept in this browser as React state that follows every other copy on the page:
// another tab, the account's list written here after a sign-in, and the other list's hook.
function useStoredIds(key, load) {
  const [ids, setState] = useState(load);
  // The list as this hook last knew it, so a click is worked out once, outside React's
  // updater (which may run twice), and the account is told exactly once.
  const current = useRef(ids);
  const setIds = useCallback((next) => { current.current = next; setState(next); }, []);
  useEffect(() => {
    const reload = () => setIds(load());
    const onStorage = (e) => { if (e.key === key) reload(); };
    window.addEventListener("storage", onStorage);
    window.addEventListener(SYNCED, reload);
    window.addEventListener(LISTS_CHANGED, reload);
    return () => {
      window.removeEventListener("storage", onStorage);
      window.removeEventListener(SYNCED, reload);
      window.removeEventListener(LISTS_CHANGED, reload);
    };
  }, [key, load, setIds]);
  return [ids, current, setIds];
}

// One star click: saved becomes unsaved and back. Pure; returns a new array, newest save last.
export const toggleId = (ids, id) => (ids.includes(id) ? ids.filter((x) => x !== id) : [...ids, id]);

export function useSaved() {
  const [ids, current, setIds] = useStoredIds(KEY, loadSaved);
  const toggle = useCallback((id) => {
    const next = toggleId(current.current, id);
    saveSaved(next);
    setIds(next);
    // Saving an archived job (from the Archived view) takes it out of Archived; the account
    // does the same on its side when the save reaches it.
    const archived = loadArchived();
    if (next.includes(id) && archived.includes(id)) {
      saveArchived(archived.filter((x) => x !== id));
      listsChanged();
    }
    pushSaved(id, next.includes(id));
  }, [current, setIds]);
  return [ids, toggle];
}

// The archived list and its two actions (HIR-740). `archive(id)` returns whether the job
// had been saved; `restore(id, resave)` takes it out of Archived and, for the Undo of a
// saved job's archive, puts the save back.
export function useArchived() {
  const [ids, current, setIds] = useStoredIds(ARCHIVED_KEY, loadArchived);
  const archive = useCallback((id) => {
    const next = archiveId({ saved: loadSaved(), archived: current.current }, id);
    saveArchived(next.archived);
    setIds(next.archived);
    if (next.wasSaved) saveSaved(next.saved);
    listsChanged();
    pushArchived(id, true);
    return next.wasSaved;
  }, [current, setIds]);
  const restore = useCallback((id, resave = false) => {
    const next = current.current.filter((x) => x !== id);
    saveArchived(next);
    setIds(next);
    if (resave) {
      const saved = loadSaved();
      if (!saved.includes(id)) saveSaved([...saved, id]);
      pushSaved(id, true);   // the account drops the archive when it saves
    } else {
      pushArchived(id, false);
    }
    listsChanged();
  }, [current, setIds]);
  return [ids, archive, restore];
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
// The link is the one the server picked (`apply_url`, HIR-843: a link a company board
// still lists before an old job-board copy); the first sighting's link only for a job
// object from before the server sent one.
export const jobUrl = (job) => job.apply_url || (job.sources || []).find((s) => s.url)?.url || "";
// Destination hostname for the Apply button (HIR-1314): strips "www." and rejects non-http(s)
// or malformed URLs so callers fall back cleanly when no host can be shown.
export function applyHost(url) {
  if (!url || typeof url !== "string") return "";
  try {
    const u = new URL(url);
    if (u.protocol !== "http:" && u.protocol !== "https:") return "";
    return u.hostname.toLowerCase().replace(/^www\./, "");
  } catch {
    return "";
  }
}
export const copyLines = (jobs) => jobs.map((j) => [j.company, j.title, jobUrl(j)].filter(Boolean).join(" — ")).join("\n");
