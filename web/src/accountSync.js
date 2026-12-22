// The account's half of the profile and saved jobs (HIR-563): the requests to the server's
// account addresses (app/accounts.py, app/account_data.py), and the one switch that says
// whether a change made in this browser is also sent to the signed-in account.
//
// Does: hold `synced`, the email of the account this browser's copy is in step with (set by
// account.js once the first sign-in's import or a later load's pull has finished), and send
// each profile save, each star click, each archive or restore (HIR-740) and the last search
// (HIR-793) to that account while it is set. The last search changes with every filter
// click, so it goes once the visitor has stopped for a moment, never once per click. Saves and archives go out one at a time, in the order they were made, so
// an Archive and its Undo cannot reach the server the other way round; profile saves and
// clears likewise, one at a time, so an older profile cannot land after a newer one (HIR-871),
// and from one open tab at a time (HIR-1026).
// Keeps the changes the account has not yet taken (HIR-850): a profile save, star, Archive
// or restore made while the account is still loading (or before the page knows who is
// signed in, while the browser holds an account's copy), and one whose send failed for a
// reason worth trying again (no connection, a server error). They wait in this browser;
// account.js lays them over the account's copy when it arrives, and they are sent once it
// has. A send the server refuses for the change itself (a job it does not know) is dropped.
// A kept profile remembers which version of the account's profile it was made on top of
// (HIR-957): if the account's profile has changed since (saved on another device, or this
// browser's own save landed before the tab closed), the kept one is dropped, never sent over it,
// unless it was made after that same own save of this browser's (HIR-1057).
// Does NOT: decide who is signed in (the server's /api/auth/state does), draw anything
// (Account.jsx), or read and write the browser's own copy (profile.js and saved.js keep
// doing that exactly as before; the server's copy is written into it by account.js).
// Imports nothing from profile.js or saved.js, which import this file.
//
// Invariants: signed out, or with accounts switched off, nothing here sends a request: the
// pushes return at once while `synced` is null. A change is kept until the account has
// taken it or refused it (in this page's memory when the browser's storage will not take it);
// signing out clears what is kept with the rest of the copy.

// Fired on window after account.js wrote the account's copy into this browser, so every
// useProfile and useSaved on the page reads it again ("storage" only reaches other tabs).
export const SYNCED = "hiring-radar:account-synced";

// The profile fields the server stores (app/account_data.py FIELDS). A browser profile may
// carry an older extra field; the server refuses a profile with one, so only these are sent.
export const FIELDS = ["role", "seniority", "languages", "degree", "degree_field", "production", "skills"];
export const toServerProfile = (p) => (p ? Object.fromEntries(FIELDS.map((f) => [f, p[f]])) : null);

// Fired on window when a change sent to the account is refused because the sign-in has run
// out (HIR-958): account.js tells the visitor at once and asks again who is signed in. Its
// `detail.lost` says whether the visitor's own change was refused; the last search, which is
// sent by itself as the visitor browses, is not one (HIR-1056).
export const SESSION_ENDED = "hiring-radar:account-session-ended";

// Fired on window when the account has taken a profile save (or clear) from this browser
// (HIR-1058): the account now holds the browser's profile, so one it refused at sign-in is
// no longer only in this browser, and account.js says so without a reload.
export const PROFILE_TAKEN = "hiring-radar:account-profile-taken";

// Fired on window when the account refuses a profile save for the profile itself (a field it
// will not take), not for the sign-in or the connection (HIR-1166). The save is not kept, so
// account.js tells the visitor, and the drawer stops saying the profile is in the account.
export const PROFILE_REFUSED = "hiring-radar:account-profile-refused";

async function send(method, path, body) {
  const init = { method, credentials: "same-origin" };
  if (body !== undefined) { init.headers = { "content-type": "application/json" }; init.body = JSON.stringify(body); }
  const r = await fetch(path, init);
  const answer = await r.json().catch(() => null);
  if (r.status === 401 && method !== "GET" && path.startsWith("/api/me")) {
    window.dispatchEvent(new CustomEvent(SESSION_ENDED, { detail: { lost: path !== "/api/me/last-search" } }));
  }
  if (!r.ok) {
    const err = new Error((answer && typeof answer.detail === "string" && answer.detail) || `${r.status} ${r.statusText}`);
    err.status = r.status;
    throw err;
  }
  return answer;
}

export const accountApi = {
  // Always 200: { enabled: false } when accounts are off; else the ways in and the user or null.
  state: () => send("GET", "/api/auth/state"),
  emailLink: (email, next) => send("POST", "/api/auth/email", { email, next }),
  signOut: () => send("POST", "/api/auth/logout"),
  signOutEverywhere: () => send("POST", "/api/auth/logout-everywhere"),
  profile: () => send("GET", "/api/me/profile"),
  putProfile: (p) => send("PUT", "/api/me/profile", toServerProfile(p)),
  clearProfile: () => send("DELETE", "/api/me/profile"),
  saved: () => send("GET", "/api/me/saved"),
  save: (id) => send("PUT", `/api/me/saved/${id}`),
  unsave: (id) => send("DELETE", `/api/me/saved/${id}`),
  archived: () => send("GET", "/api/me/archived"),
  archive: (id) => send("PUT", `/api/me/archived/${id}`),
  unarchive: (id) => send("DELETE", `/api/me/archived/${id}`),
  lastSearch: () => send("GET", "/api/me/last-search"),
  putLastSearch: (search) => send("PUT", "/api/me/last-search", search),
  importBrowser: (profile, saved, archived = []) => send("POST", "/api/me/import", { profile: toServerProfile(profile), saved, archived }),
  deleteAccount: () => send("DELETE", "/api/me"),
};

// The email of the account this browser has already sent its copy to (account.js sets it).
export const MARK = "hiring-radar.account.v1";

// The email of the account whose copy this browser holds (HIR-955). Kept apart from MARK:
// an account that refused the browser's profile owns the copy but is not marked, so the next
// load offers the profile again. Set while MARK is not, it still means "an account's copy".
export const OWNER = "hiring-radar.account-owner.v1";

let synced = null;
// Counts each time `synced` is set, so a profile send still out from before a sign-out or
// sign-in does not hold up, or join, the sending of the next one (HIR-871).
let syncRound = 0;
export const syncedWith = () => synced;
export function setSynced(email) { synced = email || null; syncRound += 1; }

// The email of the account whose copy is being loaded into this browser right now (account.js
// sets it before the import or pull, and clears it on sign-out). Changes made meanwhile are kept.
let loading = null;
export function setLoading(email) { loading = email || null; }

// --- changes the account has not taken yet (HIR-850) ---------------------------------------
// Stored as { profile: { value, n, base, over, sent } | null, ops: [{ kind: "saved" | "archived", id, on, n }] }:
// the latest profile not yet taken, and the list changes in the order made. `n` tells one
// change from another, so a change sent is removed and not a newer one made meanwhile.
// `base` is the account profile's time (its `updated_at`, null for none) that this browser's
// copy reflected when the profile was saved (HIR-957). `sent` marks one whose send has started.
// `over` lists this browser's own earlier profiles on that same `base` that were sent and then
// replaced before an answer was read (HIR-1057): one of them may already be in the account, and
// the kept one was made on top of it. One never sent cannot be there, so it is not listed. `early` marks a profile
// made before the account's copy arrived and not yet sent: if it is dropped, the visitor is told.
const PENDING = "hiring-radar.account-pending.v1";
const PENDING_MAX = 500;
const NONE = { profile: null, ops: [] };
let counter = 0;
const nextN = () => `${Date.now().toString(36)}-${(counter += 1)}-${Math.random().toString(36).slice(2, 7)}`;

const validOp = (o) => o && (o.kind === "saved" || o.kind === "archived") && Number.isInteger(o.id) && typeof o.on === "boolean";
// The kept changes this page could not write to the browser's storage (full or blocked), held
// here instead so they are still sent (HIR-958); null while storage takes them. Lost with the page.
let unstored = null;
export function readPending() {
  if (unstored) return unstored;
  try {
    const v = JSON.parse(localStorage.getItem(PENDING) || "null");
    if (!v || typeof v !== "object") return NONE;
    const profile = v.profile && typeof v.profile === "object" && "value" in v.profile ? v.profile : null;
    return { profile, ops: Array.isArray(v.ops) ? v.ops.filter(validOp) : [] };
  } catch { return NONE; }
}
function writePending(p) {
  const next = { profile: p.profile, ops: p.ops.slice(-PENDING_MAX) };
  try {
    if (!next.profile && !next.ops.length) localStorage.removeItem(PENDING);
    else localStorage.setItem(PENDING, JSON.stringify(next));
    unstored = null;
  } catch { unstored = next; }
}
export const clearPending = () => {
  writePending(NONE);
  setProfileAt(null);
  try { localStorage.removeItem(PROFILE_WRITES); } catch {}
};

// Only the kept list changes stay: the kept profile is dropped. account.js calls it before a
// sign-in that sends the browser's whole copy of this same account (one that refused the
// profile, HIR-958): that copy already carries the kept profile, and an un-star or restore in
// it must still be sent, since sending the whole copy can only add to the account.
export function dropPendingProfile() {
  const now = readPending();
  if (now.profile) writePending({ ...now, profile: null });
}

// The account profile's time (`updated_at`) this browser's copy reflects, as last heard from
// the server: on a load, an import, or this browser's own save. Null: no profile, or unknown.
const PROFILE_AT = "hiring-radar.account-profile-at.v1";
export function profileAt() { try { return localStorage.getItem(PROFILE_AT); } catch { return null; } }
function setProfileAt(at) { try { if (at) localStorage.setItem(PROFILE_AT, at); else localStorage.removeItem(PROFILE_AT); } catch {} }

// Generations of account-profile updates this browser has already seen or sent (HIR-1167):
// { gen, moved: [{ gen, from }] }. A second tab whose profile read finished before another
// tab's save landed can tell that `p.updated_at` was already superseded since its load began,
// so it neither drops a newer waiting edit nor rewinds the browser's profile or blames
// "another device".
const PROFILE_WRITES = "hiring-radar.account-profile-writes.v1";
const PROFILE_WRITES_MAX = 50;
function readProfileWrites() {
  try {
    const v = JSON.parse(localStorage.getItem(PROFILE_WRITES) || "null");
    if (!v || typeof v !== "object" || typeof v.gen !== "number") return { gen: 0, moved: [] };
    const moved = Array.isArray(v.moved) ? v.moved.filter((m) => m && typeof m.gen === "number" && "from" in m) : [];
    return { gen: v.gen, moved };
  } catch { return { gen: 0, moved: [] }; }
}
function recordProfileWrite(prevAt, baseAt, nextAt) {
  const prev = prevAt ?? null;
  const base = baseAt ?? null;
  const next = nextAt ?? null;
  const froms = [];
  if (prev !== next) froms.push(prev);
  if (base !== next && base !== prev) froms.push(base);
  if (!froms.length) return;
  try {
    const cur = readProfileWrites();
    const gen = cur.gen + 1;
    const moved = [...cur.moved, ...froms.map((from) => ({ gen, from }))].slice(-PROFILE_WRITES_MAX);
    localStorage.setItem(PROFILE_WRITES, JSON.stringify({ gen, moved }));
  } catch {}
}
export function profileGen() { return readProfileWrites().gen; }
export function profileMovedPast(mark, at) {
  if (typeof mark !== "number") return false;
  const target = at ?? null;
  if ((profileAt() ?? null) === target) return false;
  return readProfileWrites().moved.some((m) => m.gen > mark && (m.from ?? null) === target);
}

const sameProfile = (a, b) => JSON.stringify(toServerProfile(a)) === JSON.stringify(toServerProfile(b));

// The kept changes without a profile made on top of an older account profile than `at` (the
// account's `updated_at` now, and `profile` the account's profile). Pure. A profile kept before
// `base` existed counts as made on "no profile", so it is dropped whenever the account has one
// (HIR-957). Unless the account's profile is one this browser sent on that same base and did not
// hear back about (HIR-1057): then the account moved on by this browser's own save, the kept
// profile was made after it, and it stays, now based on `at`.
export function withoutStaleProfile(pending, at, profile) {
  const kept = pending.profile;
  if (!kept || (kept.base ?? null) === (at ?? null)) return pending;
  if (profile !== undefined && (kept.over || []).some((v) => sameProfile(v, profile))) {
    return { ...pending, profile: { ...kept, base: at ?? null, over: [] } };
  }
  return { ...pending, profile: null };
}

// The account's profile has just been read (a later load): a kept profile made on an older
// one is dropped, and this browser now reflects `at`. account.js calls it before laying the
// kept changes over the account's copy. Returns true when the one dropped was made before the
// account's copy arrived and never sent (HIR-1057): the visitor's edit was not saved anywhere.
export function settlePendingProfile(at, profile) {
  const prevAt = profileAt();
  const now = readPending();
  const kept = withoutStaleProfile(now, at, profile);
  if (kept !== now) writePending(kept);
  recordProfileWrite(prevAt, prevAt, at ?? null);
  setProfileAt(at ?? null);
  return Boolean(now.profile?.early && !kept.profile);
}

// The first sign-in's import has answered with the account's profile time `at`: a profile
// saved while it was out was made on top of what the import is putting in, so it is based on `at`.
export function rebasePendingProfile(at) {
  const now = readPending();
  if (now.profile) writePending({ ...now, profile: { ...now.profile, base: at ?? null, over: [] } });
  setProfileAt(at ?? null);
}

// Whether a change made now belongs to an account: one is in step, one is loading, or this
// browser holds an account's copy and the page has not yet heard who is signed in.
function forAccount() {
  if (synced || loading) return true;
  try { return Boolean(localStorage.getItem(MARK) || localStorage.getItem(OWNER)); } catch { return false; }
}

// Worth sending again later: no answer at all, a server error, or a session problem. Anything
// else (the job is unknown, the profile is refused) would fail the same way every time.
const retryable = (e) => !e?.status || e.status >= 500 || [401, 403, 408, 429].includes(e.status);

// An account's copy with the kept changes laid over it, in the order made. Pure. Saving a job
// takes it out of Archived and archiving takes it out of Saved, as saved.js does.
export function applyPending({ profile, saved, archived }, pending = NONE) {
  let p = profile;
  let s = [...(saved || [])];
  let a = [...(archived || [])];
  if (pending.profile) p = pending.profile.value;
  for (const op of pending.ops) {
    const [mine, other] = op.kind === "saved" ? [s, a] : [a, s];
    let m = mine;
    let o = other;
    if (op.on) { if (!m.includes(op.id)) m = [...m, op.id]; o = o.filter((x) => x !== op.id); }
    else m = m.filter((x) => x !== op.id);
    if (op.kind === "saved") { s = m; a = o; } else { a = m; s = o; }
  }
  return { profile: p, saved: s, archived: a };
}

const sendOp = (op, api) => (op.kind === "saved"
  ? (op.on ? api.save(op.id) : api.unsave(op.id))
  : (op.on ? api.archive(op.id) : api.unarchive(op.id)));

// The kept profile, sent; taken off the list once answered, unless a newer one replaced it.
// Taken, the account's new time is what this browser now reflects, and a newer kept profile
// made on top of this one is based on it (HIR-957).
function sendProfile(entry, api) {
  if (!entry.sent || entry.early) { const now = readPending(); if (now.profile?.n === entry.n) writePending({ ...now, profile: { ...now.profile, early: false, sent: true } }); }
  const done = () => { const now = readPending(); if (now.profile?.n === entry.n) writePending({ ...now, profile: null }); };
  const taken = (answer) => {
    const at = answer?.updated_at ?? null;
    const prevAt = profileAt();
    done();
    const now = readPending();
    if (now.profile && (now.profile.base ?? null) === (entry.base ?? null)) writePending({ ...now, profile: { ...now.profile, base: at, over: [] } });
    recordProfileWrite(prevAt, entry.base ?? null, at);
    setProfileAt(at);
    // The account holds this browser's profile now, so one it refused at sign-in is in it: the
    // browser is marked as this account's, as an accepted sign-in would have marked it, so the
    // next load (and every open tab, which sees the mark change) stops saying "only in this
    // browser" (HIR-1166).
    try { if (synced && localStorage.getItem(OWNER) === synced && localStorage.getItem(MARK) !== synced) localStorage.setItem(MARK, synced); } catch {}
    if (typeof window !== "undefined") window.dispatchEvent(new Event(PROFILE_TAKEN));
  };
  const refused = (e) => {
    if (retryable(e)) return;
    done();
    if (typeof window !== "undefined") window.dispatchEvent(new Event(PROFILE_REFUSED));
  };
  return (entry.value ? api.putProfile(entry.value) : api.clearProfile()).then(taken, refused);
}

// Which tab is sending the kept list changes (HIR-958): { tab, at, left }. A tab that finds
// another tab's claim younger than CLAIM_MS leaves the list to it, so the same change is not
// sent from two tabs at once and an Archive and its Undo cannot cross. Each page load has its
// own id (HIR-1057): one kept in sessionStorage was copied by "Duplicate tab", so the copy and
// the original both sent at once. A page that closes or reloads marks its claim `left`, so the
// reloaded page, or any other tab, picks up its sending at once rather than after CLAIM_MS.
const SENDING = "hiring-radar.account-sending.v1";
export const CLAIM_MS = 30000;
const TAB = nextN();
// The kept profile has its own claim, taken the same way (HIR-1026), so two tabs cannot each
// have a profile out at once and the older one land last.
const SENDING_PROFILE = "hiring-radar.account-sending-profile.v1";
function claim(key = SENDING) {
  try {
    const c = JSON.parse(localStorage.getItem(key) || "null");
    if (c && c.tab !== TAB && !c.left && Date.now() - c.at < CLAIM_MS) return false;
    localStorage.setItem(key, JSON.stringify({ tab: TAB, at: Date.now() }));
  } catch {}
  return true;
}
function release(key = SENDING) {
  try { if (JSON.parse(localStorage.getItem(key) || "null")?.tab === TAB) localStorage.removeItem(key); } catch {}
}
function leave() {
  for (const key of [SENDING, SENDING_PROFILE]) {
    try {
      const c = JSON.parse(localStorage.getItem(key) || "null");
      if (c?.tab === TAB) localStorage.setItem(key, JSON.stringify({ ...c, left: true }));
    } catch {}
  }
}
if (typeof window !== "undefined") window.addEventListener("pagehide", leave);

// The kept list changes, sent one at a time in the order made. Each stays on the list until the
// server has answered (HIR-958: a page closed mid-send sends it again on the next load), then
// is taken off by its `n`, so a newer change made meanwhile stays. A failure worth retrying
// leaves it first on the list and stops sending until the next change or the next load.
// A tab that finds another tab sending looks again every RETRY_MS while a change is kept
// (HIR-1057), so a star made then is sent once that tab is done or gone, without a new click.
export const RETRY_MS = 2000;
let draining = false;
let listRetry = null;
async function drain(api) {
  if (draining) return;
  draining = true;
  clearTimeout(listRetry);
  listRetry = null;
  let refused = false;
  try {
    while (synced) {
      const op = readPending().ops[0];
      if (!op) break;
      if (!claim()) { refused = true; break; }
      try { await sendOp(op, api); }
      catch (e) { if (retryable(e)) break; }
      const now = readPending();
      writePending({ ...now, ops: now.ops.filter((o) => o.n !== op.n) });
    }
  } finally { if (!refused) release(); draining = false; }
  if (refused) listRetry = setTimeout(() => { listRetry = null; if (synced) drain(api); }, RETRY_MS);
}

// The kept profile, sent one at a time (HIR-871): with two server processes, two sends in
// flight at once can be written in either order, and the account would keep the older one.
// Once a send is answered, the newest profile kept meanwhile goes next (the ones in between
// would only be overwritten). A failure worth retrying leaves it kept and stops sending until
// the next change or the next load. A send that never answers holds the queue only until
// the account is next set in step (`syncRound`).
// One tab at a time sends (HIR-1026): the kept profile is shared by every open tab, so the
// tab holding the claim also sends a newer profile saved in another tab. A tab that finds the
// claim held looks again every PROFILE_RETRY_MS while a profile is kept, so one saved just as
// the other tab let go, or left by a tab closed mid-send, is still sent.
export const PROFILE_RETRY_MS = RETRY_MS;
let sendingProfile = null;   // the syncRound whose loop is sending, or null
let profileRetry = null;
async function drainProfile(api) {
  const round = syncRound;
  if (sendingProfile === round) return;
  sendingProfile = round;
  clearTimeout(profileRetry);
  profileRetry = null;
  let refused = false;
  try {
    while (synced && syncRound === round) {
      const entry = readPending().profile;
      if (!entry) break;
      if (!claim(SENDING_PROFILE)) { refused = true; break; }
      await sendProfile(entry, api).catch(() => {});
      if (readPending().profile?.n === entry.n) break;
    }
  } finally {
    if (!refused) release(SENDING_PROFILE);
    if (sendingProfile === round) sendingProfile = null;
  }
  if (refused) profileRetry = setTimeout(() => { profileRetry = null; if (synced && syncRound === round) drainProfile(api); }, PROFILE_RETRY_MS);
}

// Everything kept, sent to the account now in step. account.js calls it once the load is done.
export function sendPending(api = accountApi) {
  if (!synced) return Promise.resolve();
  return Promise.all([drainProfile(api), drain(api)]).then(() => {});
}

// A profile saved (or cleared, with null) in the drawer, sent on to the account. One it
// replaces on the same base, if it was sent, may already be in the account, so it is listed in
// `over` (HIR-1057). Which one is in flight is not always the first on the base (the newest of
// several made while loading, or the one after a failed send), so only `sent` says.
export function pushProfile(p, api = accountApi) {
  if (!forAccount()) return;
  const now = readPending();
  const base = profileAt();
  const prev = now.profile;
  const sameBase = prev && (prev.base ?? null) === (base ?? null);
  const before = sameBase ? prev.over || [] : [];
  const over = sameBase && prev.sent && !before.some((v) => sameProfile(v, prev.value)) ? [...before, prev.value] : before;
  const entry = { value: p || null, n: nextN(), base, over, early: !synced };
  writePending({ ...now, profile: entry });
  if (synced) drainProfile(api);
}

function pushOp(kind, id, on, api) {
  if (!forAccount()) return;
  const now = readPending();
  writePending({ ...now, ops: [...now.ops, { kind, id, on, n: nextN() }] });
  if (synced) drain(api);
}

// One star click, sent on to the account.
export function pushSaved(id, saved, api = accountApi) { pushOp("saved", id, Boolean(saved), api); }

// One Archive or restore, sent on to the account (HIR-740). The account drops the save of a
// job it archives, as the browser does.
export function pushArchived(id, archived, api = accountApi) { pushOp("archived", id, Boolean(archived), api); }

// The last search (HIR-793), sent on to the account once nothing has changed for `wait` ms:
// only the latest is sent. Signing out in between sends nothing.
export const SEARCH_WAIT = 1500;
let searchTimer = null;
export function pushLastSearch(search, api = accountApi, wait = SEARCH_WAIT) {
  if (!synced || !search) return;
  clearTimeout(searchTimer);
  searchTimer = setTimeout(() => {
    searchTimer = null;
    if (synced) api.putLastSearch(search).catch(() => {});
  }, wait);
}
