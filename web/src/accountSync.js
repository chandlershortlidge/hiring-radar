// The account's half of the profile and saved jobs (HIR-563): the requests to the server's
// account addresses (app/accounts.py, app/account_data.py), and the one switch that says
// whether a change made in this browser is also sent to the signed-in account.
//
// Does: hold `synced`, the email of the account this browser's copy is in step with (set by
// account.js once the first sign-in's import or a later load's pull has finished), and send
// each profile save, each star click, each archive or restore (HIR-740) and the last search
// (HIR-793) to that account while it is set. The last search changes with every filter
// click, so it goes once the visitor has stopped for a moment, never once per click. Saves and archives go out one at a time, in the order they were made, so
// an Archive and its Undo cannot reach the server the other way round.
// Does NOT: decide who is signed in (the server's /api/auth/state does), draw anything
// (Account.jsx), or read and write the browser's own copy (profile.js and saved.js keep
// doing that exactly as before; the server's copy is written into it by account.js).
// Imports nothing from profile.js or saved.js, which import this file.
//
// Invariants: signed out, or with accounts switched off, nothing here sends a request: the
// pushes return at once while `synced` is null. A failed push is dropped quietly; the
// browser's copy keeps the change.

// Fired on window after account.js wrote the account's copy into this browser, so every
// useProfile and useSaved on the page reads it again ("storage" only reaches other tabs).
export const SYNCED = "hiring-radar:account-synced";

// The profile fields the server stores (app/account_data.py FIELDS). A browser profile may
// carry an older extra field; the server refuses a profile with one, so only these are sent.
export const FIELDS = ["role", "seniority", "languages", "degree", "degree_field", "production", "skills"];
export const toServerProfile = (p) => (p ? Object.fromEntries(FIELDS.map((f) => [f, p[f]])) : null);

async function send(method, path, body) {
  const init = { method, credentials: "same-origin" };
  if (body !== undefined) { init.headers = { "content-type": "application/json" }; init.body = JSON.stringify(body); }
  const r = await fetch(path, init);
  const answer = await r.json().catch(() => null);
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

let synced = null;
export const syncedWith = () => synced;
export function setSynced(email) { synced = email || null; }

// A profile saved (or cleared, with null) in the drawer, sent on to the account.
export function pushProfile(p, api = accountApi) {
  if (!synced) return;
  (p ? api.putProfile(p) : api.clearProfile()).catch(() => {});
}

// The saved and archived lists' changes, one request at a time in the order made. The first
// goes out at once when nothing is waiting.
let tail = null;
function inOrder(request) {
  const run = () => request().catch(() => {});
  const mine = tail ? tail.then(run) : run();
  tail = mine;
  mine.then(() => { if (tail === mine) tail = null; });
}

// One star click, sent on to the account.
export function pushSaved(id, saved, api = accountApi) {
  if (!synced) return;
  inOrder(() => (saved ? api.save(id) : api.unsave(id)));
}

// One Archive or restore, sent on to the account (HIR-740). The account drops the save of a
// job it archives, as the browser does.
export function pushArchived(id, archived, api = accountApi) {
  if (!synced) return;
  inOrder(() => (archived ? api.archive(id) : api.unarchive(id)));
}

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
