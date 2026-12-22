// @vitest-environment jsdom
// HIR-563, driven through the whole page with a stand-in server: switched off nothing
// shows; signed out the header offers Sign in and its panel the three ways in; signed in the
// browser's profile and saved jobs move into the account once, with a note; the account menu,
// the Account page, sign-out and deleting the account. The last search (HIR-793) follows the
// account from device to device.
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { act } from "react";
import { createRoot } from "react-dom/client";
import App from "./App.jsx";
import { useSaved } from "./saved.js";
import { useProfile } from "./profile.js";
import { SEARCH_WAIT, setSynced } from "./accountSync.js";
import { EDIT_REFUSED, EDIT_REFUSED_HERE, SESSION_ENDED_BEFORE_IMPORT, sessionEndedNote } from "./account.js";

globalThis.IS_REACT_ACT_ENVIRONMENT = true;

const PROFILE_KEY = "hiring-radar.profile.v2";
const SEARCH_KEY = "hiring-radar.lastSearch.v1";
const SAVED_KEY = "hiring-radar.saved.v1";
const MARK = "hiring-radar.account.v1";
const OWNER = "hiring-radar.account-owner.v1";
const ARCHIVED_KEY = "hiring-radar.archived.v1";
const PROFILE = { role: "AI engineer", seniority: ["mid"], languages: ["English"], degree: "", degree_field: "", production: true, skills: ["python"] };
const ALL_WAYS = { email: true, google: true, github: true };
const ADA = { email: "ada@example.com", methods: ["google", "email"] };

let root, host, sent, server, asked;
const reply = (method, path, body) => {
  sent.push([method, path, body]);
  if (path === "/api/auth/state") return [200, server.state];
  if (path === "/api/auth/email") return [200, { sent: true }];
  if (path === "/api/auth/logout-everywhere" && !server.state.user) return [401, { detail: "not signed in" }];
  if (path === "/api/auth/logout-everywhere") { server.state = { ...server.state, user: null }; return [200, { signed_in: false }]; }
  if (path === "/api/auth/logout") { server.state = { ...server.state, user: null }; return [200, { signed_in: false }]; }
  if (path === "/api/me/import") { const a = server.importAnswer(body); return a?.__status ? [a.__status, { detail: "refused" }] : [200, a]; }
  if (path === "/api/me/profile") return [200, { profile: server.profile }];
  if (path === "/api/me/saved") return [200, { job_ids: server.saved }];
  if (path === "/api/me/last-search" && method === "GET") return [200, { search: server.lastSearch }];
  if (path === "/api/me/last-search") { server.lastSearch = body; return [200, { search: body }]; }
  if (path.startsWith("/api/me/saved/")) return [200, {}];
  if (path === "/api/me" && method === "DELETE") { server.state = { ...server.state, user: null }; return [200, { deleted: true }]; }
  if (path === "/api/stats") return [200, { open_by_city: { Berlin: 50 }, open_by_family_city: {}, last_updated: null }];
  if (path === "/api/taxonomy") return [200, { version: 1, skills: [] }];
  if (path === "/api/skills") return [200, { total: 0, skills: [], city_totals: {} }];
  if (path === "/api/jobs/counts") return [200, { total: 0, all: 0, options: {} }];
  if (path === "/api/jobs") return [200, { jobs: [], total: 0 }];
  return [200, { reason: "few_jobs", risers: [], fallers: [] }];
};
const settle = () => act(async () => { await new Promise((r) => setTimeout(r, 300)); });
const click = async (el) => { act(() => el.click()); await settle(); };
const type = async (el, value) => {
  act(() => {
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value").set.call(el, value);
    el.dispatchEvent(new Event("input", { bubbles: true }));
  });
  await settle();
};
const byText = (sel, words) => [...host.querySelectorAll(sel)].find((el) => el.textContent.trim() === words);
const mount = async (path, ui = <App />) => {
  window.history.pushState(null, "", path);
  host = document.createElement("div"); document.body.appendChild(host); root = createRoot(host);
  act(() => root.render(ui));
  await settle();
};
// The account's writes, the last search aside: it has tests of its own below.
const writes = () => sent.filter(([m, p]) => m !== "GET" && p.startsWith("/api/") && p !== "/api/me/last-search");
const searchWrites = () => sent.filter(([m, p]) => m === "PUT" && p === "/api/me/last-search");
const stored = (key) => JSON.parse(localStorage.getItem(key) || "null");

beforeEach(() => {
  sent = []; asked = [];
  server = { state: { enabled: false }, profile: null, saved: [], lastSearch: null, importAnswer: () => ({}) };
  localStorage.clear(); sessionStorage.clear();
  vi.stubGlobal("fetch", async (url, init = {}) => {
    const u = new URL(url, "http://x");
    asked.push(u.pathname + u.search);
    const [status, body] = reply(init.method || "GET", u.pathname, init.body ? JSON.parse(init.body) : undefined);
    return { ok: status < 400, status, json: async () => body };
  });
  vi.spyOn(window, "scrollTo").mockImplementation(() => {});
});
afterEach(() => { if (host?.isConnected) { act(() => root.unmount()); host.remove(); } setSynced(null); vi.unstubAllGlobals(); vi.restoreAllMocks(); });

describe("accounts switched off", () => {
  it("draws nothing new and sends nothing but the one question", async () => {
    localStorage.setItem(PROFILE_KEY, JSON.stringify(PROFILE));
    localStorage.setItem(SAVED_KEY, "[4]");
    await mount("/berlin");
    expect(host.querySelector(".hdr-actions").textContent).not.toMatch(/Sign in/);
    expect(host.querySelector(".avatar, .acct-note")).toBeNull();
    expect(sent.filter(([, p]) => p.startsWith("/api/auth") || p.startsWith("/api/me")).map(([m, p]) => `${m} ${p}`)).toEqual(["GET /api/auth/state"]);
    expect(writes()).toEqual([]);
    expect(stored(PROFILE_KEY)).toEqual(PROFILE);
  });

  it("a server that cannot be asked reads as switched off", async () => {
    vi.stubGlobal("fetch", async () => { throw new TypeError("Failed to fetch"); });
    await mount("/");
    await act(async () => { await new Promise((r) => setTimeout(r, 4200)); }); // the retries
    expect(host.querySelector(".hdr-actions").textContent).not.toMatch(/Sign in/);
  }, 10_000);
});

describe("signed out", () => {
  beforeEach(() => { server.state = { enabled: true, providers: ALL_WAYS, user: null }; });

  it("offers Sign in, and the panel offers Google, GitHub and an emailed link", async () => {
    await mount("/berlin");
    await click(byText(".hdr-actions button", "Sign in"));
    const panel = host.querySelector('[role="dialog"][aria-label="Sign in"]');
    expect(panel.textContent).toContain("Accounts are optional. Signing in keeps your profile and saved jobs on every device.");
    const links = [...panel.querySelectorAll("a.signin-way")].map((a) => [a.textContent, a.getAttribute("href")]);
    expect(links).toEqual([
      ["Continue with Google", "/api/auth/google?next=%2Fberlin"],
      ["Continue with GitHub", "/api/auth/github?next=%2Fberlin"],
    ]);
    expect(byText("button", "Email me a sign-in link")).toBeTruthy();
    expect(writes()).toEqual([]); // opening the panel sends nothing
  });

  it("sends the emailed link and says to check the inbox", async () => {
    await mount("/berlin");
    await click(byText(".hdr-actions button", "Sign in"));
    await type(host.querySelector("#signin-email"), " ada@example.com ");
    await act(async () => { host.querySelector("form.signin-email").requestSubmit(); });
    await settle();
    expect(writes()).toEqual([["POST", "/api/auth/email", { email: "ada@example.com", next: "/berlin" }]]);
    expect(host.querySelector(".signin-sent").textContent).toContain("Check your inbox");
    expect(host.querySelector(".signin-sent").textContent).toContain("ada@example.com");
  });

  it("shows only the ways in the server has set up", async () => {
    server.state.providers = { email: true, google: false, github: true };
    await mount("/berlin");
    await click(byText(".hdr-actions button", "Sign in"));
    expect([...host.querySelectorAll("a.signin-way")].map((a) => a.textContent)).toEqual(["Continue with GitHub"]);
  });

  it("forgets which account this browser was in step with", async () => {
    localStorage.setItem(MARK, "ada@example.com");
    await mount("/berlin");
    expect(localStorage.getItem(MARK)).toBeNull();
  });

  // HIR-837: a session that ended without Sign out (expired, account deleted on the phone,
  // cookie cleared) left the last account's copy here, and the next sign-in sent it on.
  it("clears a copy left by an account whose session ended without Sign out", async () => {
    localStorage.setItem(MARK, "ada@example.com");
    localStorage.setItem(PROFILE_KEY, JSON.stringify(PROFILE));
    localStorage.setItem(SAVED_KEY, "[4,9]");
    localStorage.setItem(ARCHIVED_KEY, "[12]");
    localStorage.setItem(SEARCH_KEY, JSON.stringify({ city: "berlin", at: 1 }));
    await mount("/berlin");
    expect(localStorage.getItem(MARK)).toBeNull();
    expect(stored(PROFILE_KEY)).toBeNull();
    expect(stored(SAVED_KEY) || []).toEqual([]);
    expect(stored(ARCHIVED_KEY) || []).toEqual([]);
    expect(stored(SEARCH_KEY)).toBeNull();
    expect(writes().filter(([, p]) => p.startsWith("/api/me"))).toEqual([]); // nothing sent to any account
  });

  it("sends the next person to sign in nothing of the last one's", async () => {
    localStorage.setItem(MARK, "ada@example.com");
    localStorage.setItem(PROFILE_KEY, JSON.stringify(PROFILE));
    localStorage.setItem(SAVED_KEY, "[4,9]");
    await mount("/berlin");                        // Ada's session has ended: nobody signed in
    act(() => root.unmount()); host.remove();
    server.state = { ...server.state, user: { email: "bob@example.com", methods: ["github"] } };
    server.importAnswer = (body) => ({ profile: body.profile, profile_from: body.profile ? "browser" : null, job_ids: body.saved, skipped: [], archived: body.archived });
    await mount("/berlin");                        // Bob signs in on the same browser
    expect(writes()).toEqual([["POST", "/api/me/import", { profile: null, saved: [], archived: [] }]]);
    expect(localStorage.getItem(MARK)).toBe("bob@example.com");
  });

  // HIR-955: Ada's profile was refused, so her copy was never marked; her session then ended.
  it("clears a copy left by an account that refused the browser's profile, so the next sign-in gets none of it", async () => {
    localStorage.setItem(PROFILE_KEY, JSON.stringify(PROFILE));
    localStorage.setItem(SAVED_KEY, "[70,71]");
    server.state = { enabled: true, providers: ALL_WAYS, user: ADA };
    server.importAnswer = (body) => (body.profile ? { __status: 422 } : { profile: null, profile_from: null, job_ids: body.saved, skipped: [], archived: [] });
    await mount("/berlin");                        // Ada signs in; her profile is refused
    expect(localStorage.getItem(MARK)).toBeNull();
    expect(stored(SAVED_KEY)).toEqual([70, 71]);
    act(() => root.unmount()); host.remove();
    server.state = { ...server.state, user: null };
    await mount("/berlin");                        // her session ends: nobody signed in
    expect(stored(SAVED_KEY) || []).toEqual([]);
    expect(stored(PROFILE_KEY)).toBeNull();
    act(() => root.unmount()); host.remove();
    sent = [];
    server.state = { ...server.state, user: { email: "bob@example.com", methods: ["github"] } };
    server.importAnswer = (body) => ({ profile: body.profile, profile_from: null, job_ids: body.saved, skipped: [], archived: body.archived });
    await mount("/berlin");                        // Bob signs in on the same browser
    expect(writes()).toEqual([["POST", "/api/me/import", { profile: null, saved: [], archived: [] }]]);
  });

  it("leaves a visitor who never signed in here their own profile and saved jobs", async () => {
    localStorage.setItem(PROFILE_KEY, JSON.stringify(PROFILE));
    localStorage.setItem(SAVED_KEY, "[4,9]");
    await mount("/berlin");
    expect(stored(PROFILE_KEY)).toEqual(PROFILE);
    expect(stored(SAVED_KEY)).toEqual([4, 9]);
  });
});

describe("signed in", () => {
  beforeEach(() => { server.state = { enabled: true, providers: ALL_WAYS, user: ADA }; });

  it("on first sign-in moves the browser's profile and saved jobs into the account once, and says so", async () => {
    localStorage.setItem(PROFILE_KEY, JSON.stringify({ ...PROFILE, german: true }));
    localStorage.setItem(SAVED_KEY, "[4,9]");
    server.importAnswer = (body) => ({ profile: body.profile, profile_from: "browser", job_ids: [1, 4, 9], skipped: [] });
    await mount("/berlin");
    expect(writes()).toEqual([["POST", "/api/me/import", { profile: PROFILE, saved: [4, 9], archived: [] }]]);
    expect(host.querySelector(".acct-note").textContent).toBe(" Your profile and 2 saved jobs from this browser are now in your account.");
    expect(stored(SAVED_KEY)).toEqual([1, 4, 9]);
    expect(localStorage.getItem(MARK)).toBe("ada@example.com");
    await click(host.querySelector('.acct-note button[aria-label="Dismiss"]'));
    expect(host.querySelector(".acct-note")).toBeNull();
  });

  // HIR-955: Bob was still signed in here when Ada opened her emailed link and confirmed it,
  // so no signed-out page loaded between the two.
  it("signing in straight over another account sends none of that account's copy", async () => {
    localStorage.setItem(MARK, "bob@example.com");
    localStorage.setItem(PROFILE_KEY, JSON.stringify(PROFILE));
    localStorage.setItem(SAVED_KEY, "[4,9]");
    localStorage.setItem(ARCHIVED_KEY, "[12]");
    localStorage.setItem(SEARCH_KEY, JSON.stringify({ city: "berlin", at: 1 }));
    server.importAnswer = (body) => ({ profile: body.profile, profile_from: null, job_ids: body.saved, skipped: [], archived: body.archived });
    await mount("/berlin");
    expect(writes().filter(([, p]) => p.startsWith("/api/me"))).toEqual([["POST", "/api/me/import", { profile: null, saved: [], archived: [] }]]);
    expect(searchWrites()).toEqual([]);
    expect(stored(PROFILE_KEY)).toBeNull();
    expect(stored(SAVED_KEY) || []).toEqual([]);
    expect(localStorage.getItem(MARK)).toBe("ada@example.com");
    expect(host.querySelector(".acct-note")).toBeNull();
  });

  it("on a later load reads the account's copy into the page, and the profile button shows it", async () => {
    localStorage.setItem(MARK, "ada@example.com");
    server.profile = { ...PROFILE, skills: ["python", "sql", "rag"] };
    server.saved = [7];
    await mount("/berlin");
    expect(writes()).toEqual([]);
    expect(stored(PROFILE_KEY).skills).toEqual(["python", "sql", "rag"]);
    expect(stored(SAVED_KEY)).toEqual([7]);
    expect(host.querySelector('[aria-label="Your profile"]').textContent).toBe("3 skills in your profile");
    expect(host.querySelector(".acct-note")).toBeNull();
  });

  it("shows the email's first letter, and a menu with Account and Sign out", async () => {
    localStorage.setItem(MARK, "ada@example.com");
    await mount("/berlin");
    const avatar = host.querySelector(".avatar");
    expect(avatar.textContent).toBe("A");
    expect(avatar.getAttribute("aria-label")).toBe("Your account, ada@example.com");
    expect(byText(".hdr-actions button", "Sign in")).toBeUndefined();
    await click(avatar);
    expect([...host.querySelectorAll('.acct-menu [role="menuitem"]')].map((m) => m.textContent)).toEqual(["Account", "Sign out"]);
    await click(byText('.acct-menu [role="menuitem"]', "Account"));
    expect(window.location.pathname).toBe("/account");
    const page = host.querySelector(".account-page");
    expect(page.querySelector(".acct-facts").textContent).toBe("Emailada@example.comSigned in withGoogle, Emailed link");
    expect(page.querySelector('a[href="/api/me/export"]').textContent).toBe("Download my data");
  });

  it("signing out ends the session and takes the account's copy off this browser", async () => {
    localStorage.setItem(MARK, "ada@example.com");
    server.profile = PROFILE; server.saved = [7];
    await mount("/berlin");
    await click(host.querySelector(".avatar"));
    await click(byText('.acct-menu [role="menuitem"]', "Sign out"));
    expect(writes()).toEqual([["POST", "/api/auth/logout", undefined]]);
    expect(localStorage.getItem(PROFILE_KEY)).toBeNull();
    expect(stored(SAVED_KEY)).toEqual([]);
    expect(localStorage.getItem(MARK)).toBeNull();
    expect(localStorage.getItem(SEARCH_KEY)).toBeNull();   // the last search goes too (HIR-793)
    expect(byText(".hdr-actions button", "Sign in")).toBeTruthy();
    expect(host.querySelector('[aria-label="Your profile"]').textContent).toBe("Add your profile");
  });

  it("signing out on all devices ends every session and takes the account's copy off this browser", async () => {
    localStorage.setItem(MARK, "ada@example.com");
    server.profile = PROFILE; server.saved = [7];
    await mount("/account");
    await click(byText(".account-page button", "Sign out on all devices"));
    expect(writes()).toEqual([["POST", "/api/auth/logout-everywhere", undefined]]);
    expect(localStorage.getItem(PROFILE_KEY)).toBeNull();
    expect(stored(SAVED_KEY)).toEqual([]);
    expect(localStorage.getItem(MARK)).toBeNull();
    expect(byText(".hdr-actions button", "Sign in")).toBeTruthy();
  });

  // HIR-1168: phone and laptop signed in; the laptop signed out in another tab; then Sign out
  // on all devices from the laptop's old Account page. Nothing was signed out, so it must say so.
  it("signing out on all devices from a page whose sign-in has ended says nothing was signed out", async () => {
    localStorage.setItem(MARK, "ada@example.com");
    server.profile = PROFILE; server.saved = [7];
    await mount("/account");
    expect(byText(".account-page dd", "ada@example.com")).toBeTruthy();
    server.state = { ...server.state, user: null };   // signed out in another tab
    await click(byText(".account-page button", "Sign out on all devices"));
    expect(writes()).toEqual([["POST", "/api/auth/logout-everywhere", undefined]]);
    expect(window.location.pathname).toBe("/account");
    expect(host.querySelector('.account-page [role="alert"]').textContent).toBe(
      "Nothing was signed out, because you were already signed out on this device. Sign in, then press Sign out on all devices again.");
    expect(host.querySelector(".account-page").textContent).toMatch(/You are not signed in\./);
    expect(byText(".account-page button", "Sign in")).toBeTruthy();
    expect(localStorage.getItem(PROFILE_KEY)).toBeNull();   // the ended sign-in's copy leaves too
    expect(localStorage.getItem(MARK)).toBeNull();
  });

  it("deletes the account only once DELETE is typed", async () => {
    localStorage.setItem(MARK, "ada@example.com");
    server.profile = PROFILE;
    await mount("/account");
    const del = byText(".account-page button", "Delete my account");
    expect(del.disabled).toBe(true);
    await type(host.querySelector("#acct-confirm"), "delete");
    expect(del.disabled).toBe(true);
    await type(host.querySelector("#acct-confirm"), "DELETE");
    expect(del.disabled).toBe(false);
    await click(del);
    expect(writes()).toEqual([["DELETE", "/api/me", undefined]]);
    expect(localStorage.getItem(PROFILE_KEY)).toBeNull();
    expect(window.location.pathname).not.toBe("/account");
    expect(byText(".hdr-actions button", "Sign in")).toBeTruthy();
  });

  it("each star click and profile save goes to the account too", async () => {
    localStorage.setItem(MARK, "ada@example.com");
    let toggle;
    function Star() { const [, t] = useSaved(); toggle = t; return null; }
    await mount("/berlin", <><App /><Star /></>);
    act(() => toggle(12)); act(() => toggle(12));
    await settle();
    expect(writes()).toEqual([["PUT", "/api/me/saved/12", undefined], ["DELETE", "/api/me/saved/12", undefined]]);
  });
});

// HIR-850: a change made while the account is still loading, or whose send failed, is not
// undone by the account's copy arriving.
describe("signed in, a change the account has not taken yet", () => {
  beforeEach(() => {
    server.state = { enabled: true, providers: ALL_WAYS, user: ADA };
    localStorage.setItem(MARK, "ada@example.com");
  });
  // The page's fetch, with the account's saved list held until `open()` is called.
  const holdSaved = () => {
    let open;
    const gate = new Promise((r) => { open = r; });
    vi.stubGlobal("fetch", async (url, init = {}) => {
      const u = new URL(url, "http://x");
      if (u.pathname === "/api/me/saved" && (init.method || "GET") === "GET") await gate;
      const [status, body] = reply(init.method || "GET", u.pathname, init.body ? JSON.parse(init.body) : undefined);
      return { ok: status < 400, status, json: async () => body };
    });
    return () => open();
  };

  it("a star clicked while the account is loading is kept, and sent once it has loaded", async () => {
    const open = holdSaved();
    let toggle;
    function Star() { const [, t] = useSaved(); toggle = t; return null; }
    await mount("/berlin", <><App /><Star /></>);
    act(() => toggle(42));
    await settle();
    expect(stored(SAVED_KEY)).toEqual([42]);
    expect(writes()).toEqual([]);            // nothing goes out before the account is in
    open();
    await settle();
    expect(stored(SAVED_KEY)).toEqual([42]); // not overwritten by the account's empty list
    expect(writes()).toEqual([["PUT", "/api/me/saved/42", undefined]]);
  });

  it("a star whose send failed is kept on the next load, and sent again", async () => {
    let toggle;
    function Star() { const [, t] = useSaved(); toggle = t; return null; }
    const down = (url, init = {}) => {
      const u = new URL(url, "http://x");
      if (u.pathname.startsWith("/api/me/saved/")) return { ok: false, status: 503, json: async () => null };
      const [status, body] = reply(init.method || "GET", u.pathname, init.body ? JSON.parse(init.body) : undefined);
      return { ok: status < 400, status, json: async () => body };
    };
    vi.stubGlobal("fetch", async (url, init) => down(url, init));
    await mount("/berlin", <><App /><Star /></>);
    act(() => toggle(42));
    await settle();
    act(() => root.unmount()); host.remove(); setSynced(null);
    // The next load: the account never got the star, and the server is back.
    vi.stubGlobal("fetch", async (url, init = {}) => {
      const u = new URL(url, "http://x");
      const [status, body] = reply(init.method || "GET", u.pathname, init.body ? JSON.parse(init.body) : undefined);
      return { ok: status < 400, status, json: async () => body };
    });
    sent = [];
    await mount("/berlin");
    expect(stored(SAVED_KEY)).toEqual([42]);
    expect(writes()).toEqual([["PUT", "/api/me/saved/42", undefined]]);
  });

  it("a star refused because the sign-in ran out says so at once, and is not kept for the next person (HIR-958)", async () => {
    let toggle;
    function Star() { const [, t] = useSaved(); toggle = t; return null; }
    const expired = (url, init = {}) => {
      const u = new URL(url, "http://x");
      if (u.pathname.startsWith("/api/me/saved/")) { server.state = { ...server.state, user: null }; sent.push([init.method, u.pathname]); return { ok: false, status: 401, json: async () => ({ detail: "not signed in" }) }; }
      const [status, body] = reply(init.method || "GET", u.pathname, init.body ? JSON.parse(init.body) : undefined);
      return { ok: status < 400, status, json: async () => body };
    };
    vi.stubGlobal("fetch", async (url, init) => expired(url, init));
    await mount("/berlin", <><App /><Star /></>);
    act(() => toggle(42));
    await settle();
    const note = host.querySelector(".acct-note").textContent;
    expect(note).toContain("You are no longer signed in, so your latest changes were not saved to your account");
    expect(note).toContain("Sign in again, then make those changes again.");
    expect(note).not.toContain("keep your changes");   // the change is gone; signing in does not bring it back (HIR-1056)
    expect(byText("button", "Sign in")).toBeTruthy();   // the header shows the visitor signed out
    expect(localStorage.getItem("hiring-radar.account-pending.v1")).toBeNull();
    expect(localStorage.getItem(MARK)).toBeNull();
    expect(stored(SAVED_KEY) || []).toEqual([]);
  });

  it("signing out clears what was kept, so the next account is not sent it", async () => {
    const open = holdSaved();
    let toggle;
    function Star() { const [, t] = useSaved(); toggle = t; return null; }
    await mount("/berlin", <><App /><Star /></>);
    act(() => toggle(42));
    open();
    await settle();
    await click(host.querySelector(".avatar"));
    await click(byText('.acct-menu [role="menuitem"]', "Sign out"));
    expect(localStorage.getItem("hiring-radar.account-pending.v1")).toBeNull();
  });
});

// HIR-1058: a profile the account refused is only in this browser, and signing out deletes it.
describe("a profile the account refused", () => {
  const refuse = (body) => (body.profile ? { __status: 422 } : { profile: null, profile_from: null, job_ids: body.saved, skipped: [], archived: [] });
  const drawerSays = async () => {
    await click(host.querySelector('[aria-label="Your profile"]'));
    return host.querySelector(".drawer-head p").textContent;
  };
  beforeEach(() => {
    server.state = { enabled: true, providers: ALL_WAYS, user: ADA };
    localStorage.setItem(PROFILE_KEY, JSON.stringify(PROFILE));
    server.importAnswer = refuse;
  });

  it("the Account page says the profile is only in this browser, and warns that signing out deletes it", async () => {
    await mount("/account");
    const page = host.querySelector(".account-page");
    expect(page.textContent).toContain("Your profile could not be added to your account, so it is only in this browser.");
    expect(page.textContent).not.toContain("Your profile and saved jobs are kept in your account");
    expect(page.textContent).not.toContain("Your profile and saved jobs stay in your account");
    expect(page.querySelector(".acct-warn").textContent).toContain("Your profile is only in this browser, so signing out, here or on all devices, deletes it.");
  });

  it("the menu's Sign out opens the Account page and its warning instead of signing out at once", async () => {
    await mount("/berlin");
    await click(host.querySelector(".avatar"));
    await click(byText('.acct-menu [role="menuitem"]', "Sign out"));
    expect(writes().filter(([, p]) => p.startsWith("/api/auth/"))).toEqual([]);
    expect(window.location.pathname).toBe("/account");
    expect(stored(PROFILE_KEY)).toEqual(PROFILE);
    expect(host.querySelector(".acct-warn")).toBeTruthy();
  });

  it("once a corrected profile is taken, the drawer says it is in the account without a reload", async () => {
    let save;
    function Saver() { const [, s] = useProfile(); save = s; return null; }
    await mount("/berlin", <><App /><Saver /></>);
    act(() => save({ ...PROFILE, skills: ["sql"] }));
    await settle();
    expect(writes().at(-1)[0]).toBe("PUT");
    expect(writes().at(-1)[1]).toBe("/api/me/profile");
    expect(await drawerSays()).toBe("Saved in this browser and in your account.");
  });

  it("on a later visit the drawer says this browser only while the account loads, and if loading fails", async () => {
    localStorage.setItem(OWNER, "ada@example.com");  // refused at an earlier sign-in: owned, not marked
    server.importAnswer = () => ({ __status: 503 });
    await mount("/berlin");
    expect(await drawerSays()).toBe("Saved in this browser.");
  });

  // HIR-1166 from here to the end of this group.
  it("an accepted correction marks the browser, so a later visit whose load fails no longer warns", async () => {
    let save;
    function Saver() { const [, s] = useProfile(); save = s; return null; }
    await mount("/berlin", <><App /><Saver /></>);
    act(() => save({ ...PROFILE, skills: ["sql"] }));
    await settle();
    expect(localStorage.getItem(MARK)).toBe("ada@example.com");
    act(() => root.unmount()); host.remove();
    vi.stubGlobal("fetch", async (url, init = {}) => {
      const u = new URL(url, "http://x");
      if (u.pathname.startsWith("/api/me/") && (init.method || "GET") === "GET") return { ok: false, status: 503, json: async () => ({}) };
      const [status, body] = reply(init.method || "GET", u.pathname, init.body ? JSON.parse(init.body) : undefined);
      return { ok: status < 400, status, json: async () => body };
    });
    await mount("/berlin");
    expect(await drawerSays()).toBe("Saved in this browser and in your account.");
    await click(host.querySelector('[aria-label="Close"]') || host.querySelector(".drawer .x"));
    await click(host.querySelector(".avatar"));
    await click(byText('.acct-menu [role="menuitem"]', "Sign out"));
    expect(writes().filter(([, p]) => p === "/api/auth/logout")).toHaveLength(1);
  });

  it("a correction taken in another tab clears this tab's warning", async () => {
    await mount("/account");
    expect(host.querySelector(".acct-warn")).toBeTruthy();
    localStorage.setItem(MARK, "ada@example.com");   // the other tab's save was taken
    act(() => { window.dispatchEvent(new StorageEvent("storage", { key: MARK, newValue: "ada@example.com" })); });
    await settle();
    expect(host.querySelector(".acct-warn")).toBeNull();
    expect(host.querySelector(".account-page").textContent).toContain("Your profile and saved jobs stay in your account");
  });

  it("the menu's Sign out on the Account page itself signs out", async () => {
    await mount("/account");
    await click(host.querySelector(".avatar"));
    await click(byText('.acct-menu [role="menuitem"]', "Sign out"));
    expect(writes().filter(([, p]) => p === "/api/auth/logout")).toHaveLength(1);
  });

  it("a signed-out visit after the refusal says the profile was deleted", async () => {
    await mount("/berlin");                        // refused at sign-in
    act(() => root.unmount()); host.remove();
    server.state = { ...server.state, user: null };
    await mount("/berlin");                        // her session has ended
    expect(stored(PROFILE_KEY)).toBeNull();
    expect(host.querySelector(".acct-note").textContent.trim()).toBe(sessionEndedNote(false, true));
    expect(host.querySelector(".acct-note").textContent).not.toContain("get them back");
  });

  it("a sign-in that ends in the open tab says the profile was deleted, not that it comes back", async () => {
    let toggle;
    function Star() { const [, t] = useSaved(); toggle = t; return null; }
    vi.stubGlobal("fetch", async (url, init = {}) => {
      const u = new URL(url, "http://x");
      if (u.pathname.startsWith("/api/me/saved/")) { server.state = { ...server.state, user: null }; return { ok: false, status: 401, json: async () => ({ detail: "not signed in" }) }; }
      const [status, body] = reply(init.method || "GET", u.pathname, init.body ? JSON.parse(init.body) : undefined);
      return { ok: status < 400, status, json: async () => body };
    });
    await mount("/berlin", <><App /><Star /></>);
    act(() => toggle(42));
    await settle();
    expect(host.querySelector(".acct-note").textContent.trim()).toBe(sessionEndedNote(true, true));
    expect(host.querySelector(".acct-note").textContent).toContain("so it has been deleted");
    expect(stored(PROFILE_KEY)).toBeNull();
  });

  it("a later save refused too says the change stays in this browser, and a reload still has it", async () => {
    let save;
    function Saver() { const [, s] = useProfile(); save = s; return null; }
    vi.stubGlobal("fetch", async (url, init = {}) => {
      const u = new URL(url, "http://x");
      if (u.pathname === "/api/me/profile" && init.method === "PUT") { sent.push(["PUT", u.pathname]); return { ok: false, status: 422, json: async () => ({ detail: "unknown skills" }) }; }
      const [status, body] = reply(init.method || "GET", u.pathname, init.body ? JSON.parse(init.body) : undefined);
      return { ok: status < 400, status, json: async () => body };
    });
    await mount("/berlin", <><App /><Saver /></>);
    const edited = { ...PROFILE, seniority: ["senior"] };
    act(() => save(edited));
    await settle();
    expect(sent).toContainEqual(["PUT", "/api/me/profile"]);
    const note = host.querySelector(".acct-note").textContent.trim();
    expect(note).toBe(EDIT_REFUSED_HERE);
    expect(note).not.toContain("shows the profile in your account");
    act(() => root.unmount()); host.remove();
    await mount("/berlin");
    expect(stored(PROFILE_KEY)).toEqual(edited);
  });

  it("an accepted save after a refused one takes the refused-save note away", async () => {
    let save;
    function Saver() { const [, s] = useProfile(); save = s; return null; }
    let puts = 0;
    vi.stubGlobal("fetch", async (url, init = {}) => {
      const u = new URL(url, "http://x");
      if (u.pathname === "/api/me/profile" && init.method === "PUT" && ++puts === 1) { sent.push(["PUT", u.pathname]); return { ok: false, status: 422, json: async () => ({ detail: "unknown skills" }) }; }
      const [status, body] = reply(init.method || "GET", u.pathname, init.body ? JSON.parse(init.body) : undefined);
      return { ok: status < 400, status, json: async () => body };
    });
    await mount("/berlin", <><App /><Saver /></>);
    act(() => save({ ...PROFILE, seniority: ["senior"] }));
    await settle();
    expect(host.querySelector(".acct-note").textContent.trim()).toBe(EDIT_REFUSED_HERE);
    act(() => save({ ...PROFILE, seniority: ["mid"] }));
    await settle();
    expect(puts).toBe(2);
    expect(host.querySelector(".acct-note")).toBeNull();
  });

  it("the Account page with an accepted profile still says it stays in the account", async () => {
    server.importAnswer = (body) => ({ profile: body.profile, profile_from: "browser", job_ids: body.saved, skipped: [], archived: [] });
    await mount("/account");
    const page = host.querySelector(".account-page");
    expect(page.textContent).toContain("Your profile and saved jobs stay in your account and leave this browser.");
    expect(page.querySelector(".acct-warn")).toBeNull();
  });
});

// HIR-1166: a later profile save the account refuses for the profile itself.
describe("a profile save the account refuses", () => {
  beforeEach(() => {
    server.state = { enabled: true, providers: ALL_WAYS, user: ADA };
    server.profile = PROFILE;
    localStorage.setItem(MARK, "ada@example.com");
    vi.stubGlobal("fetch", async (url, init = {}) => {
      const u = new URL(url, "http://x");
      if (u.pathname === "/api/me/profile" && init.method === "PUT") { sent.push(["PUT", u.pathname]); return { ok: false, status: 422, json: async () => ({ detail: "degree_field must be text of at most 200 characters" }) }; }
      const [status, body] = reply(init.method || "GET", u.pathname, init.body ? JSON.parse(init.body) : undefined);
      return { ok: status < 400, status, json: async () => body };
    });
  });

  it("tells the visitor, and the drawer no longer says it is in the account", async () => {
    let save;
    function Saver() { const [, s] = useProfile(); save = s; return null; }
    await mount("/berlin", <><App /><Saver /></>);
    act(() => save({ ...PROFILE, skills: ["python", "sql"] }));
    await settle();
    expect(sent).toContainEqual(["PUT", "/api/me/profile"]);
    expect(host.querySelector(".acct-note").textContent.trim()).toBe(EDIT_REFUSED);
    await click(host.querySelector('[aria-label="Your profile"]'));
    expect(host.querySelector(".drawer-head p").textContent).toBe("Saved in this browser.");
  });

  it("an accepted save after a refused one takes the note away", async () => {
    let save;
    function Saver() { const [, s] = useProfile(); save = s; return null; }
    let puts = 0;
    vi.stubGlobal("fetch", async (url, init = {}) => {
      const u = new URL(url, "http://x");
      if (u.pathname === "/api/me/profile" && init.method === "PUT" && ++puts === 1) { sent.push(["PUT", u.pathname]); return { ok: false, status: 422, json: async () => ({ detail: "degree_field must be text of at most 200 characters" }) }; }
      const [status, body] = reply(init.method || "GET", u.pathname, init.body ? JSON.parse(init.body) : undefined);
      return { ok: status < 400, status, json: async () => body };
    });
    await mount("/berlin", <><App /><Saver /></>);
    act(() => save({ ...PROFILE, skills: ["python", "sql"] }));
    await settle();
    expect(host.querySelector(".acct-note").textContent.trim()).toBe(EDIT_REFUSED);
    act(() => save({ ...PROFILE, skills: ["python", "go"] }));
    await settle();
    expect(puts).toBe(2);
    expect(host.querySelector(".acct-note")).toBeNull();
    await click(host.querySelector('[aria-label="Your profile"]'));
    expect(host.querySelector(".drawer-head p").textContent).toBe("Saved in this browser and in your account.");
  });
});

// HIR-1166: the sign-in ends during the first transfer; nothing is the account's yet, so nothing is cleared.
describe("a sign-in that ends during the first transfer", () => {
  it("says the copy was not added, and leaves it in this browser", async () => {
    server.state = { enabled: true, providers: ALL_WAYS, user: ADA };
    localStorage.setItem(PROFILE_KEY, JSON.stringify(PROFILE));
    localStorage.setItem(SAVED_KEY, "[5]");
    server.importAnswer = () => { server.state = { ...server.state, user: null }; return { __status: 401 }; };
    await mount("/berlin");
    expect(host.querySelector(".acct-note").textContent.trim()).toBe(SESSION_ENDED_BEFORE_IMPORT);
    expect(stored(PROFILE_KEY)).toEqual(PROFILE);
    expect(stored(SAVED_KEY)).toEqual([5]);
  });
});

describe("the Account page signed out", () => {
  it("says so and offers Sign in", async () => {
    server.state = { enabled: true, providers: ALL_WAYS, user: null };
    await mount("/account");
    const page = host.querySelector(".account-page");
    expect(page.textContent).toContain("You are not signed in.");
    await click(byText(".account-page button", "Sign in"));
    expect(host.querySelector('[role="dialog"][aria-label="Sign in"]')).toBeTruthy();
  });
});

// HIR-793: the last search follows the account from device to device.
describe("signed in, the last search", () => {
  const MENUS = { seniorities: ["junior"], german: "not_required", degree: "any", production: "any", window: "open", text: "" };
  const FROM = { seniorities: [], german: "not_required", degree: "any", production: "any", window: "open", text: "" };
  const laptop = { path: "/berlin/ai-engineer/market", menus: MENUS, from: FROM, query: "", sort: null, at: Date.now() - 60_000 };
  const wait = () => act(async () => { await new Promise((r) => setTimeout(r, SEARCH_WAIT + 200)); });
  beforeEach(() => {
    server.state = { enabled: true, providers: ALL_WAYS, user: ADA };
    localStorage.setItem(MARK, "ada@example.com");
    server.profile = { ...PROFILE, seniority: [], languages: ["English"] };
  });

  it("made on the laptop opens on the phone, a new browser with nothing remembered", async () => {
    server.lastSearch = laptop;
    await mount("/");
    expect(window.location.pathname).toBe("/berlin/ai-engineer/market");
    expect(host.querySelector('.qchip[aria-label^="Seniority:"]').textContent).toBe("Junior▾");
    expect(searchWrites()).toEqual([]);   // nothing new to send back
  });

  it("made here goes to the account once the visitor stops clicking", async () => {
    await mount("/munich");
    await click(byText(".tabs a, .tabs button", "Skill demand") || [...host.querySelectorAll("a")].find((a) => a.textContent.trim() === "Skill demand"));
    await wait();
    expect(searchWrites().at(-1)[2].path).toBe("/munich/market");
    expect(server.lastSearch.path).toBe("/munich/market");
  });

  it("is not started by a link opened and left as it was", async () => {
    await mount("/munich");
    await wait();
    expect(searchWrites()).toEqual([]);
    expect(localStorage.getItem(SEARCH_KEY)).toBeNull();
  });

  it("an older one in this browser gives way to the account's newer one", async () => {
    localStorage.setItem(SEARCH_KEY, JSON.stringify({ ...laptop, path: "/munich", at: laptop.at - 60_000 }));
    server.lastSearch = laptop;
    await mount("/");
    expect(window.location.pathname).toBe("/berlin/ai-engineer/market");
    await wait();
    expect(server.lastSearch.path).toBe("/berlin/ai-engineer/market");
  });
});

// HIR-956: clearing the last person's copy moved the menus their profile had set (German
// went back to "any"), and the page took that for a new search: it stored Ada's Berlin search
// again with the current time, so it outranked the next person's own and replaced it.
describe("after a session ends, the last search", () => {
  const MENUS = { seniorities: ["junior"], german: "not_required", degree: "any", production: "any", window: "open", text: "" };
  const FROM = { seniorities: [], german: "not_required", degree: "any", production: "any", window: "open", text: "" };
  const adas = { path: "/berlin/ai-engineer/market", menus: MENUS, from: FROM, query: "", sort: null, at: Date.now() - 3_600_000 };
  // Bob's own search, made a minute ago on another device, with no profile.
  const NONE = { ...FROM, german: "any" };
  const bobs = { path: "/munich", menus: NONE, from: NONE, query: "", sort: null, at: Date.now() - 60_000 };
  const BOB = { email: "bob@example.com", methods: ["github"] };
  const wait = () => act(async () => { await new Promise((r) => setTimeout(r, SEARCH_WAIT + 200)); });
  beforeEach(() => {
    // Ada's copy: a profile that sets the German menu, and her search with Junior chosen by hand.
    localStorage.setItem(MARK, "ada@example.com");
    localStorage.setItem(PROFILE_KEY, JSON.stringify({ ...PROFILE, seniority: [] }));
    localStorage.setItem(SEARCH_KEY, JSON.stringify(adas));
    server.state = { enabled: true, providers: ALL_WAYS, user: null };
  });
  const bobSignsIn = async () => {
    act(() => root.unmount()); host.remove();
    sent = [];
    server.state = { ...server.state, user: BOB };
    server.profile = null; server.saved = []; server.lastSearch = bobs;
    server.importAnswer = (body) => ({ profile: body.profile, profile_from: null, job_ids: body.saved, skipped: [], archived: body.archived });
    await mount("/");
    await wait();
  };

  it("is not stored again when the page clears an ended session, and the next person keeps their own", async () => {
    await mount("/");                              // Ada's session has ended: nobody signed in
    await wait();
    expect(stored(SEARCH_KEY)).toBeNull();
    await bobSignsIn();
    expect(searchWrites()).toEqual([]);
    expect(server.lastSearch).toEqual(bobs);
    expect(stored(SEARCH_KEY)).toEqual(bobs);
  });

  it("is not stored again after Sign out, and the next person keeps their own", async () => {
    server.state = { ...server.state, user: ADA };
    server.profile = { ...PROFILE, seniority: [] }; server.lastSearch = adas;
    await mount("/");                              // Ada, signed in, back on her Berlin search
    expect(window.location.pathname).toBe("/berlin/ai-engineer/market");
    expect(host.querySelector('.qchip[aria-label^="Seniority:"]').textContent).toBe("Junior▾");
    await click(host.querySelector(".avatar"));
    await click(byText('.acct-menu [role="menuitem"]', "Sign out"));
    await wait();
    expect(stored(SEARCH_KEY)).toBeNull();
    await bobSignsIn();
    expect(searchWrites()).toEqual([]);
    expect(server.lastSearch).toEqual(bobs);
  });
});

// HIR-1055: after the copy was cleared the page forgot which page it was on, so the first
// search made next was taken for the page settling and never stored; and the job list's
// search box kept the old words while the list was no longer filtered by them.
describe("after Sign out, the next search", () => {
  const signOut = async () => {
    await click(host.querySelector(".avatar"));
    await click(byText('.acct-menu [role="menuitem"]', "Sign out"));
    await act(async () => { await new Promise((r) => setTimeout(r, SEARCH_WAIT + 200)); });
  };
  const option = (words) => [...host.querySelectorAll(".qopt")].find((b) => b.querySelector(".t").textContent === words);
  const viewJobs = () => [...host.querySelectorAll("button")].find((b) => b.textContent.startsWith("View jobs"));
  const lastJobs = () => new URLSearchParams(asked.filter((a) => a.startsWith("/api/jobs?")).at(-1).split("?")[1]);
  beforeEach(() => {
    localStorage.setItem(MARK, "ada@example.com");
    server.state = { enabled: true, providers: ALL_WAYS, user: ADA };
    server.lastSearch = null;
  });

  it("empties the search box with the list it filtered", async () => {
    localStorage.setItem(PROFILE_KEY, JSON.stringify(PROFILE)); server.profile = PROFILE;
    await mount("/berlin");
    await type(host.querySelector("#q"), "acme");
    expect(lastJobs().get("q")).toBe("acme");
    await signOut();
    expect(host.querySelector("#q").value).toBe("");
    expect(lastJobs().get("q")).toBeNull();
  });

  it("is stored when it starts on the home page", async () => {
    localStorage.setItem(PROFILE_KEY, JSON.stringify(PROFILE)); server.profile = PROFILE;
    await mount("/");
    expect(window.location.pathname).toBe("/");
    await signOut();
    expect(stored(SEARCH_KEY)).toBeNull();
    await click(viewJobs());
    expect(window.location.pathname).not.toBe("/");
    expect(stored(SEARCH_KEY)?.path).toBe(window.location.pathname);
  });

  it("is stored when it goes back from the home page to the page just left", async () => {
    localStorage.setItem(PROFILE_KEY, JSON.stringify(PROFILE)); server.profile = PROFILE;
    await mount("/berlin/ai-engineer");
    await click(host.querySelector('.qchip[aria-label^="Seniority:"]'));
    await click(option("Junior"));
    expect(stored(SEARCH_KEY)?.path).toBe("/berlin/ai-engineer");
    await click(host.querySelector("a.home"));
    expect(window.location.pathname).toBe("/");
    await signOut();
    expect(stored(SEARCH_KEY)).toBeNull();
    await click(viewJobs());
    expect(window.location.pathname).toBe("/berlin/ai-engineer");
    expect(stored(SEARCH_KEY)?.path).toBe("/berlin/ai-engineer");
  });

  it("is stored when it starts on the home page of an ended session", async () => {
    localStorage.setItem(PROFILE_KEY, JSON.stringify(PROFILE));
    server.state = { ...server.state, user: null };
    await mount("/");
    await act(async () => { await new Promise((r) => setTimeout(r, SEARCH_WAIT + 200)); });
    expect(window.location.pathname).toBe("/");
    expect(stored(SEARCH_KEY)).toBeNull();
    await click(viewJobs());
    expect(stored(SEARCH_KEY)?.path).toBe(window.location.pathname);
  });

  it("is stored when signing out changed no menu", async () => {
    server.profile = null;                         // an account with no profile: no menu moves
    await mount("/berlin");
    await signOut();
    expect(stored(SEARCH_KEY)).toBeNull();
    await click(host.querySelector('.qchip[aria-label^="Seniority:"]'));
    await click(option("Junior"));
    expect(stored(SEARCH_KEY)?.path).toBe("/berlin");
    expect(stored(SEARCH_KEY)?.menus.seniorities).toEqual(["junior"]);
  });

  // HIR-1167 (827-1): signing out on a city page (or on /account opened from it), going home
  // via the logo, and clicking View jobs back to that same city must remember the search.
  it("is stored when signing out on a city page, clicking the logo, and clicking View jobs (HIR-1167)", async () => {
    localStorage.setItem(PROFILE_KEY, JSON.stringify(PROFILE)); server.profile = PROFILE;
    await mount("/berlin/ai-engineer");
    await signOut();
    expect(stored(SEARCH_KEY)).toBeNull();
    await click(host.querySelector("a.home"));
    expect(window.location.pathname).toBe("/");
    await click(viewJobs());
    expect(window.location.pathname).toBe("/berlin/ai-engineer");
    expect(stored(SEARCH_KEY)?.path).toBe("/berlin/ai-engineer");
  });

  it("is stored when signing out on /account from a city page, clicking the logo, and clicking View jobs (HIR-1167)", async () => {
    localStorage.setItem(PROFILE_KEY, JSON.stringify(PROFILE)); server.profile = PROFILE;
    await mount("/berlin/ai-engineer");
    await click(host.querySelector(".avatar"));
    await click(byText('.acct-menu [role="menuitem"]', "Account"));
    expect(window.location.pathname).toBe("/account");
    await click(byText(".account-page button", "Sign out"));
    await act(async () => { await new Promise((r) => setTimeout(r, SEARCH_WAIT + 200)); });
    expect(stored(SEARCH_KEY)).toBeNull();
    await click(host.querySelector("a.home"));
    expect(window.location.pathname).toBe("/");
    await click(viewJobs());
    expect(window.location.pathname).toBe("/berlin/ai-engineer");
    expect(stored(SEARCH_KEY)?.path).toBe("/berlin/ai-engineer");
  });
});

// HIR-1056: a sign-in that ended is found by the next thing the page sends, often only the
// search just typed. The page is cleared as before; the note says only what is true, the
// search box empties with the list, and a change still waiting to be sent is mentioned.
describe("a sign-in that has ended", () => {
  const PENDING = "hiring-radar.account-pending.v1";
  let urls;
  const stub = (refuse) => {
    urls = [];
    vi.stubGlobal("fetch", async (url, init = {}) => {
      const u = new URL(url, "http://x");
      urls.push(u);
      const method = init.method || "GET";
      if (refuse(method, u.pathname)) { server.state = { ...server.state, user: null }; sent.push([method, u.pathname]); return { ok: false, status: 401, json: async () => ({ detail: "not signed in" }) }; }
      const [status, body] = reply(method, u.pathname, init.body ? JSON.parse(init.body) : undefined);
      return { ok: status < 400, status, json: async () => body };
    });
  };
  const wait = () => act(async () => { await new Promise((r) => setTimeout(r, SEARCH_WAIT + 300)); });

  it("found by a typed search: no claim of a lost change, and the box and the list agree", async () => {
    server.state = { enabled: true, providers: ALL_WAYS, user: ADA };
    server.profile = PROFILE; server.saved = [5];
    localStorage.setItem(MARK, "ada@example.com");
    stub((method, path) => method === "PUT" && path === "/api/me/last-search");
    await mount("/berlin");
    expect(stored(SAVED_KEY)).toEqual([5]);
    await type(host.querySelector("#q"), "acme");
    expect(urls.some((u) => u.pathname === "/api/jobs" && u.searchParams.get("q") === "acme")).toBe(true);
    await wait();
    expect(sent).toContainEqual(["PUT", "/api/me/last-search"]);
    expect(host.querySelector(".acct-note").textContent.trim()).toBe(sessionEndedNote(false));
    expect(host.querySelector(".acct-note").textContent).not.toContain("not saved");
    expect(stored(SAVED_KEY) || []).toEqual([]);   // the account's copy still leaves the browser (HIR-837)
    expect(host.querySelector("#q").value).toBe("");
    const last = urls.filter((u) => u.pathname === "/api/jobs").at(-1);
    expect(last.searchParams.get("q")).toBeNull();
  });

  it("a star still waiting to be sent, dropped when the page opens signed out, is mentioned", async () => {
    server.state = { enabled: true, providers: ALL_WAYS, user: null };
    localStorage.setItem(MARK, "ada@example.com");
    localStorage.setItem(SAVED_KEY, "[42]");
    localStorage.setItem(PENDING, JSON.stringify({ profile: null, ops: [{ kind: "saved", id: 42, on: true, n: "a" }] }));
    stub(() => false);
    await mount("/berlin");
    expect(host.querySelector(".acct-note").textContent.trim()).toBe(sessionEndedNote(true));
    expect(stored(SAVED_KEY) || []).toEqual([]);
    expect(localStorage.getItem(PENDING)).toBeNull();
  });

  it("with nothing waiting to be sent, the page opens signed out with no note", async () => {
    server.state = { enabled: true, providers: ALL_WAYS, user: null };
    localStorage.setItem(MARK, "ada@example.com");
    localStorage.setItem(SAVED_KEY, "[42]");
    stub(() => false);
    await mount("/berlin");
    expect(host.querySelector(".acct-note")).toBeNull();
    expect(stored(SAVED_KEY) || []).toEqual([]);
  });

  // HIR-1166: another tab's sign-out clears shared storage (including MARK and OWNER); a star
  // in this still-open tab gets 401 and must say the change was not saved, not "still in this browser".
  it("after another tab signed out and cleared storage, a star getting 401 says the change was not saved", async () => {
    server.state = { enabled: true, providers: ALL_WAYS, user: ADA };
    server.profile = PROFILE; server.saved = [5];
    localStorage.setItem(MARK, "ada@example.com");
    localStorage.setItem(OWNER, "ada@example.com");
    stub((method, path) => method === "PUT" && path === "/api/me/saved/42");
    let toggle;
    function Star() { const [, t] = useSaved(); toggle = t; return null; }
    await mount("/berlin", <><App /><Star /></>);
    // Tab A signs out: server session ends and shared storage is cleared.
    server.state = { ...server.state, user: null };
    for (const key of [MARK, OWNER, PROFILE_KEY, SAVED_KEY]) {
      const oldValue = localStorage.getItem(key);
      localStorage.removeItem(key);
      await act(async () => { window.dispatchEvent(new StorageEvent("storage", { key, oldValue, newValue: null })); });
    }
    act(() => toggle(42));
    await settle();
    expect(sent).toContainEqual(["PUT", "/api/me/saved/42"]);
    const note = host.querySelector(".acct-note").textContent.trim();
    expect(note).not.toBe(SESSION_ENDED_BEFORE_IMPORT);
    expect(note).toBe(sessionEndedNote(true));
    expect(note).toContain("not saved");
  });
});
