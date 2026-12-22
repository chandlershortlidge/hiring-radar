// Accounts on the site (HIR-563): who is signed in, and keeping the browser's profile and
// saved jobs in step with the account.
//
// Does: ask the server once per page load whether accounts are on and who is signed in
// (/api/auth/state, which always answers 200, so a signed-out page has no failed request).
// Signed in, it brings this browser into step with the account: the first time this browser
// sees the account, the browser's profile and saved jobs are sent to it (the server keeps
// its own profile if it has one, and joins the saved lists) and a short note says what moved;
// on every later load the account's copy is read and written into the browser. From then on
// every save in the drawer and every star click is also sent to the account (accountSync.js).
// A change made while the account is loading, or one whose send failed, is not lost to the
// account's copy (HIR-850): it is laid over that copy when it arrives, then sent. A profile
// edit made while loading, after another device changed the profile, is not sent over that
// change: it is dropped, and the visitor is told (HIR-1057).
// Archived jobs (HIR-740, HIR-788) work the same way: archived in this browser while
// signed out, they join the account's list at the first sign-in, and from then on each
// Archive or restore is sent like a star click.
// The last search (HIR-793) is kept in step after that, the newer copy winning: a search made
// on the phone opens on the laptop, and one made here while signed out reaches the account.
// A change the account refuses because the sign-in ran out in an open tab is not kept for a
// later sign-in: the visitor is told at once, and the page clears the copy as below (HIR-958).
// Signing out, or deleting the account, also clears the profile, saved and archived jobs
// and the last search from this browser, so a shared computer does not keep them. So does a
// session that ended any other way (expired, the account deleted from another device, the
// cookie cleared): seen signed out while the browser still holds an account's copy, the page
// clears that copy, so the next person to sign in here is not sent the last one's (HIR-837).
// Does NOT: draw anything (Account.jsx), work out fit (profile.js, unchanged: it reads the
// browser's copy as before), or store anything the server did not send. With accounts
// switched off it sends the one question and nothing else, and changes nothing on the page.
//
// Invariants: the browser's copy stays the one every part of the page reads; the account is
// only ever written into it here, followed by the SYNCED event. A sync that fails leaves the
// browser's copy as it was and sends nothing on.
import { useCallback, useEffect, useRef, useState } from "react";
import { withRetry } from "./api.js";
import { MARK, OWNER, PROFILE_REFUSED, PROFILE_TAKEN, SESSION_ENDED, SYNCED, accountApi, applyPending, clearPending, dropPendingProfile, profileGen, profileMovedPast, readPending, rebasePendingProfile, sendPending, setLoading, setSynced, settlePendingProfile } from "./accountSync.js";
import { loadProfile, storeProfile } from "./profile.js";
import { loadArchived, loadSaved, saveArchived, saveSaved } from "./saved.js";
import { LAST_SEARCH, SEARCH_CLEARED, readSearch, writeSearch } from "./lastSearch.js";

// MARK (accountSync.js) is the email of the account this browser has already sent its copy
// to. While it is set, the browser's profile and saved jobs are that account's copy, not a
// signed-out visitor's own: seen signed out with it set, the page clears the copy along with
// it (HIR-837). OWNER (accountSync.js) is whose copy it is, set even when MARK is not (an
// account that refused the profile): another account signing in clears that copy before its
// first sign-in sends anything, and so does a signed-out load (HIR-955).

export const METHOD_NAMES = { google: "Google", github: "GitHub", email: "Emailed link" };

const browser = {
  profile: loadProfile,
  saved: loadSaved,
  archived: loadArchived,
  mark: () => { try { return localStorage.getItem(MARK); } catch { return null; } },
  setMark: (email) => { try { if (email) localStorage.setItem(MARK, email); else localStorage.removeItem(MARK); } catch {} },
  // A browser marked before OWNER existed is owned by its mark.
  owner: () => { try { return localStorage.getItem(OWNER) || localStorage.getItem(MARK); } catch { return null; } },
  setOwner: (email) => { try { if (email) localStorage.setItem(OWNER, email); else localStorage.removeItem(OWNER); } catch {} },
  pending: readPending,
  clearPending,
  dropPendingProfile,
  settleProfile: settlePendingProfile,
  rebaseProfile: rebasePendingProfile,
  profileGen,
  profileMovedPast,
  write: (profile, saved, archived = []) => { storeProfile(profile); saveSaved(saved); saveArchived(archived); window.dispatchEvent(new Event(SYNCED)); },
  search: readSearch,
  writeSearch: (search) => { writeSearch(search); window.dispatchEvent(new Event(search ? LAST_SEARCH : SEARCH_CLEARED)); },
};

const plural = (n, one, many) => `${n} ${n === 1 ? one : many}`;

// The note after the browser's copy went into the account, or null when nothing moved and
// nothing was kept back. Pure.
export function importNote({ hadProfile, profileFrom, moved }) {
  const parts = [];
  if (profileFrom === "browser") parts.push("your profile");
  if (moved > 0) parts.push(plural(moved, "saved job", "saved jobs"));
  const kept = hadProfile && profileFrom === "server" ? "Your account already had a profile, so that one is kept." : "";
  if (!parts.length) return kept || null;
  const what = parts.join(" and ");
  const verb = parts.length > 1 || moved > 1 ? "are" : "is";
  return [`${what[0].toUpperCase()}${what.slice(1)} from this browser ${verb} now in your account.`, kept].filter(Boolean).join(" ");
}

// The note when a profile edit made while the account loaded is dropped, because the account's
// profile had been changed on another device since this browser last saw it (HIR-1057).
export const EDIT_DROPPED = "Your profile was changed on another device, so the change you made here while your account was loading was not saved. Make it again if you still want it.";

// Brings this browser into step with the signed-in account; returns the note to show, or
// null. `api` and `local` are passed in so the rules can be tested without a server.
export async function syncAccount(user, api = accountApi, local = browser) {
  const owner = local.owner();
  if (owner && owner !== user.email) {
    // Another account's copy (switched straight from one account to the next, with no
    // signed-out load between): it is not this visitor's to send, so it goes first (HIR-955).
    local.clearPending();
    local.setMark(null);
    local.setOwner(null);
    local.write(null, [], []);
    local.writeSearch(null);
  }
  if (local.mark() === user.email) {
    const gen = local.profileGen ? local.profileGen() : null;
    const [p, s, a] = await Promise.all([api.profile(), api.saved(), api.archived()]);
    // If another tab in this browser already saved (or loaded) past `p.updated_at` while this
    // load was in flight, `p` is stale: keep this browser's newer profile and any waiting edit
    // instead of dropping it or blaming another device (HIR-1167).
    const stale = gen !== null && Boolean(local.profileMovedPast?.(gen, p.updated_at ?? null));
    // A kept profile made on an older account profile than this one (changed on another
    // device since, or this browser's own save that landed) is dropped, not sent over it (HIR-957).
    // A profile edit made while this loaded, never sent, and dropped so: say so (HIR-1057).
    const lost = stale ? false : local.settleProfile(p.updated_at ?? null, p.profile ?? null);
    // Changes not yet in the account (made while this loaded, or whose send failed) are laid
    // over its copy rather than lost; account.js's caller sends them once this is done.
    const mine = applyPending({ profile: stale ? local.profile() : p.profile, saved: s.job_ids, archived: a.job_ids }, local.pending());
    local.write(mine.profile, mine.saved, mine.archived);
    return lost ? EDIT_DROPPED : null;
  }
  // Anything kept so far is already in the browser's copy that is about to be sent whole
  // (another account's copy was cleared above). The copy is sent whole, but the account only
  // adds what it is sent, so an un-star or restore kept for this same account (one that
  // refused the profile last time) stays kept and is sent after, not undone (HIR-958).
  if (owner === user.email) local.dropPendingProfile();
  else local.clearPending();
  const profile = local.profile();
  const saved = local.saved();
  const archived = local.archived();
  let r;
  let refused = false;
  try {
    r = await api.importBrowser(profile, saved, archived);
  } catch (e) {
    // A profile the server will not take (a skill since taken off the list, say) must not
    // keep the saved jobs out: send them alone.
    if (e.status !== 422 || !profile) throw e;
    refused = true;
    r = await api.importBrowser(null, saved, archived);
  }
  const moved = saved.length - (r.skipped || []).length;
  // A profile saved while the import was out was made on top of what it brings (HIR-957).
  local.rebaseProfile(r.updated_at ?? null);
  if (refused && !r.profile) {
    // The account has no profile and could not take this one: it stays in this browser, and
    // the browser is not marked, so the next load offers it again instead of reading the
    // account's empty profile over it. A save in the drawer still goes to the account.
    const mine = applyPending({ profile, saved: r.job_ids, archived: r.archived }, local.pending());
    local.write(mine.profile, mine.saved, mine.archived);
    local.setOwner(user.email); // the saved jobs written here are the account's (HIR-955)
    const kept = "Your profile could not be added to your account, so it stays in this browser for now.";
    return [importNote({ hadProfile: false, profileFrom: null, moved }), kept].filter(Boolean).join(" ");
  }
  const mine = applyPending({ profile: r.profile, saved: r.job_ids, archived: r.archived }, local.pending());
  local.write(mine.profile, mine.saved, mine.archived);
  local.setMark(user.email);
  local.setOwner(user.email);
  return importNote({ hadProfile: Boolean(profile), profileFrom: r.profile_from, moved });
}

// Whether `email`'s account refused this browser's profile at sign-in: it owns the browser's
// copy but did not mark it, which syncAccount does only then. The profile drawer then says the
// profile is in this browser only (HIR-959). Reads storage, writes nothing.
export function profileRefused(email, local = browser) {
  return Boolean(email) && local.owner() === email && local.mark() !== email;
}

// The last search, kept in step with the account (HIR-793): the newer of the two wins, by the
// time the browser made it. The account's is written into this browser (and the page told);
// this browser's is sent to the account. Same time, or neither has one: nothing moves.
export async function syncLastSearch(api = accountApi, local = browser) {
  const { search: theirs } = await api.lastSearch();
  const mine = local.search();
  if (theirs && (!mine || theirs.at > mine.at)) local.writeSearch(theirs);
  else if (mine && (!theirs || mine.at > theirs.at)) await api.putLastSearch(mine);
}

// The note when the page finds the sign-in has ended (HIR-958, HIR-1056). The page then clears
// the account's copy, as any ended session does (HIR-837), so nothing is kept for whoever signs
// in next. It says only what is true: the copy has left this page and signing in brings it
// back; and, when a change of the visitor's was refused or still waiting to be sent (`lost`),
// that it was not saved and has to be made again: it is not kept, so signing in cannot send it.
// A search alone is not such a change. A profile the account refused (`profileDeleted`) is
// cleared with the rest but is in no account, so signing in cannot bring it back: the note
// says it was deleted (HIR-1166). Pure.
export function sessionEndedNote(lost, profileDeleted = false) {
  if (profileDeleted) {
    return lost
      ? "You are no longer signed in, so your latest changes were not saved to your account, and your saved jobs have been cleared from this page. Your profile was only in this browser, not in your account, so it has been deleted. Sign in again to get your saved jobs back, then fill in your profile again."
      : "You are no longer signed in, so your saved jobs have been cleared from this page. Your profile was only in this browser, not in your account, so it has been deleted. Sign in again to get your saved jobs back, then fill in your profile again.";
  }
  return lost
    ? "You are no longer signed in, so your latest changes were not saved to your account, and your profile and saved jobs have been cleared from this page. Sign in again, then make those changes again."
    : "You are no longer signed in, so your profile and saved jobs have been cleared from this page. Sign in again to get them back.";
}

// The note when the sign-in ends before this browser's copy ever went to the account (its
// first transfer refused): the page clears nothing, since none of it is an account's (HIR-1166).
export const SESSION_ENDED_BEFORE_IMPORT = "You are no longer signed in, so your profile and saved jobs were not added to your account. They are still in this browser. Sign in again to add them.";

// The note when the account refuses a profile save for the profile itself (HIR-1166): the
// change is not in the account, and the next load reads the account's profile over it.
export const EDIT_REFUSED = "Your latest profile change could not be saved to your account, so it is only on this page for now: the next time the page opens, it shows the profile in your account. Check your profile and save it again.";
// The same, when the account refused this browser's profile at sign-in and so has none of its
// own: the change stays in this browser, and the next load offers it to the account again.
export const EDIT_REFUSED_HERE = "Your latest profile change could not be saved to your account, so it stays only in this browser. Check your profile and save it again.";

// Whether this browser holds a profile that is in no account: one an account refused at
// sign-in (it owns the copy but never marked it, HIR-959). Clearing it deletes the only copy.
function profileOnlyHere() {
  try {
    const owner = localStorage.getItem(OWNER);
    return Boolean(owner) && localStorage.getItem(MARK) !== owner && Boolean(loadProfile());
  } catch { return false; }
}

// Clears the account's copy from this browser: profile, saved and archived jobs, last search,
// and the marks that said whose copy it was.
function forgetBrowser() {
  setSynced(null);
  setLoading(null);
  clearPending();
  browser.setMark(null);
  browser.setOwner(null);
  browser.write(null, [], []);
  browser.writeSearch(null);
}

// Everything the header, the sign-in panel and the Account page need. `state` is null until
// the server has answered, then { enabled, providers, user }; a server that cannot be asked
// reads as accounts off, so the page looks exactly as it did before accounts.
export function useAccount() {
  const [state, setState] = useState(null);
  const [note, setNote] = useState(null);
  // The account refused the profile at sign-in (HIR-959), so it is in this browser only. Read
  // from storage as soon as the sync starts, so a later load says so while it syncs and if the
  // sync fails (HIR-1058); false again once the account takes a profile save.
  const [refused, setRefused] = useState(false);
  // True only while this tab's first transfer (unmarked, unowned browser) is in flight, so a
  // 401 after another tab signed out and cleared shared storage is not mistaken for one (HIR-1166).
  const firstTransfer = useRef(false);
  // An ended sign-in's note. One that says a change was lost is not replaced by one that does
  // not: the note never drops what was lost (HIR-1056).
  const tellEnded = useCallback((lost, deleted) => {
    const text = sessionEndedNote(Boolean(lost), Boolean(deleted));
    const lostNotes = [sessionEndedNote(true), sessionEndedNote(true, true)];
    setNote((n) => (!lost && lostNotes.includes(n) ? n : text));
  }, []);
  const load = useCallback(() => withRetry(() => accountApi.state()).then(setState, () => setState({ enabled: false })), []);
  useEffect(() => { load(); }, [load]);

  const email = state?.enabled ? state.user?.email || null : null;
  useEffect(() => {
    if (!state?.enabled) return undefined;
    if (!email) {
      // A copy still marked as an account's, with nobody signed in: that session ended
      // without Sign out (expired, deleted elsewhere). Clear it, as Sign out would have. A
      // change still waiting to be sent goes with it, so say so (HIR-1056).
      if (browser.owner()) {
        const waiting = readPending();
        const deleted = profileOnlyHere();
        forgetBrowser();
        // A profile in no account goes too, and its owner is told (HIR-1166).
        if (waiting.profile || waiting.ops.length || deleted) tellEnded(waiting.profile || waiting.ops.length, deleted);
      }
      setRefused(false);
      setSynced(null);
      setLoading(null);
      return undefined;
    }
    let live = true;
    setRefused(profileRefused(email));
    // Changes made from now until the account's copy is in are kept and sent after (HIR-850).
    setLoading(email);
    firstTransfer.current = !browser.owner();
    syncAccount(state.user).then(
      (n) => {
        if (!live) return;
        firstTransfer.current = false;
        setRefused(profileRefused(email));
        setSynced(email);
        setLoading(null);
        sendPending();
        if (n) setNote(n);
        syncLastSearch().catch(() => {});
      },
      () => { if (live) firstTransfer.current = false; },
    );
    return () => { live = false; firstTransfer.current = false; };
  }, [state?.enabled, email]); // eslint-disable-line react-hooks/exhaustive-deps

  // A profile save the account took: the profile is in the account now, even one it refused at
  // sign-in (HIR-1058). A reload would find the same by sending the browser's copy again.
  // A later save the account refused (HIR-1166) is in this browser only: say so, and the drawer
  // stops saying it is in the account until a save is taken.
  // Which note depends on whether the account has a profile the next load reads over this one.
  useEffect(() => {
    const taken = () => { setRefused(false); setNote((n) => (n === EDIT_REFUSED || n === EDIT_REFUSED_HERE ? null : n)); };
    const notTaken = () => { setNote(profileRefused(email) ? EDIT_REFUSED_HERE : EDIT_REFUSED); setRefused(true); };
    window.addEventListener(PROFILE_TAKEN, taken);
    window.addEventListener(PROFILE_REFUSED, notTaken);
    return () => { window.removeEventListener(PROFILE_TAKEN, taken); window.removeEventListener(PROFILE_REFUSED, notTaken); };
  }, [email]);

  // Another open tab marked the browser as the account's, its corrected profile taken (HIR-1166):
  // this tab reads the mark again, so its warning goes too.
  useEffect(() => {
    if (!email) return undefined;
    const changed = (e) => { if (e.key === null || e.key === MARK || e.key === OWNER) setRefused(profileRefused(email)); };
    window.addEventListener("storage", changed);
    return () => window.removeEventListener("storage", changed);
  }, [email]);

  // A change refused because the sign-in ran out: say so now, and ask again who is signed in.
  useEffect(() => {
    if (!email) return undefined;
    // A refused change outranks a refused search: the note never drops what was lost. Before
    // this tab's first transfer has finished, nothing here is the account's yet, so the page
    // clears nothing, and the note does not say it did (HIR-1166).
    const ended = (e) => {
      if (firstTransfer.current) setNote(SESSION_ENDED_BEFORE_IMPORT);
      else tellEnded(e.detail?.lost, profileOnlyHere());
      load();
    };
    window.addEventListener(SESSION_ENDED, ended);
    return () => window.removeEventListener(SESSION_ENDED, ended);
  }, [email, load, tellEnded]);

  // Signed out (or deleted): the account's copy leaves this browser with the session.
  const forget = useCallback(() => {
    forgetBrowser();
    setNote(null);
  }, []);
  const signOut = useCallback(async () => {
    await accountApi.signOut();
    forget();
    await load();
  }, [forget, load]);
  // Every device's sign-in ends, this one's too (HIR-1031); here it is like Sign out.
  // Refused because this browser's sign-in had already ended (HIR-1168): nothing was signed
  // out anywhere. Ask again who is signed in (the page then clears the ended copy itself) and
  // pass the refusal on, so the Account page says so instead of looking done.
  const signOutEverywhere = useCallback(async () => {
    try {
      await accountApi.signOutEverywhere();
    } catch (err) {
      if (err.status === 401) await load();
      throw err;
    }
    forget();
    await load();
  }, [forget, load]);
  const deleteAccount = useCallback(async () => {
    await accountApi.deleteAccount();
    forget();
    await load();
  }, [forget, load]);

  return { state, enabled: Boolean(state?.enabled), user: state?.enabled ? state.user : null, profileRefused: refused, note, dismissNote: () => setNote(null), signOut, signOutEverywhere, deleteAccount };
}
