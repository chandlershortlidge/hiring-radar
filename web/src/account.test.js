// @vitest-environment jsdom
// HIR-563: the rules that keep the browser's profile and saved jobs in step with an account,
// without a server. The page itself, driven as a visitor would, is in Account.page.test.jsx.
import { afterEach, describe, expect, it, vi } from "vitest";
import { EDIT_DROPPED, importNote, profileRefused, syncAccount } from "./account.js";
import { CLAIM_MS, FIELDS, PROFILE_RETRY_MS, RETRY_MS, MARK, applyPending, clearPending, profileAt, pushArchived, pushProfile, pushSaved, readPending, sendPending, setLoading, setSynced, toServerProfile, withoutStaleProfile } from "./accountSync.js";
import { loadProfile, storeProfile } from "./profile.js";

const PROFILE = { role: "AI engineer", seniority: ["mid"], languages: ["English"], degree: "", degree_field: "", production: true, skills: ["python"] };
const ADA = { email: "ada@example.com", methods: ["google"] };

// A stand-in for the browser's storage, recording what account.js writes into it.
function local({ profile = null, saved = [], archived = [], mark = null, owner = null, search = null, pending = { profile: null, ops: [] } } = {}) {
  const l = { stored: { profile, saved, archived, mark }, owned: owner, search: search, writes: [], kept: pending };
  l.pending = () => l.kept;
  l.clearPending = () => { l.kept = { profile: null, ops: [] }; };
  l.dropPendingProfile = () => { l.kept = { ...l.kept, profile: null }; };
  l.settleProfile = (at, profile) => { const was = l.kept; l.kept = withoutStaleProfile(l.kept, at, profile); l.at = at; return Boolean(was.profile?.early && !l.kept.profile); };
  l.rebaseProfile = (at) => { if (l.kept.profile) l.kept = { ...l.kept, profile: { ...l.kept.profile, base: at } }; l.at = at; };
  l.profile = () => l.stored.profile;
  l.saved = () => l.stored.saved;
  l.archived = () => l.stored.archived;
  l.mark = () => l.stored.mark;
  l.setMark = (m) => { l.stored.mark = m; };
  l.owner = () => l.owned || l.stored.mark;
  l.setOwner = (o) => { l.owned = o; };
  l.writeSearch = (x) => { l.search = x; };
  l.write = (p, s, a = []) => { l.stored.profile = p; l.stored.saved = s; l.stored.archived = a; l.writes.push([p, s]); };
  return l;
}

const refused = () => Object.assign(new Error("unknown profile fields"), { status: 422 });

describe("the note after the first sign-in", () => {
  it("names what moved, in one sentence", () => {
    expect(importNote({ hadProfile: true, profileFrom: "browser", moved: 3 })).toBe("Your profile and 3 saved jobs from this browser are now in your account.");
    expect(importNote({ hadProfile: true, profileFrom: "browser", moved: 0 })).toBe("Your profile from this browser is now in your account.");
    expect(importNote({ hadProfile: false, profileFrom: null, moved: 1 })).toBe("1 saved job from this browser is now in your account.");
    expect(importNote({ hadProfile: false, profileFrom: null, moved: 2 })).toBe("2 saved jobs from this browser are now in your account.");
  });

  it("says when the account's own profile was kept over this browser's", () => {
    expect(importNote({ hadProfile: true, profileFrom: "server", moved: 2 }))
      .toBe("2 saved jobs from this browser are now in your account. Your account already had a profile, so that one is kept.");
    expect(importNote({ hadProfile: true, profileFrom: "server", moved: 0 })).toBe("Your account already had a profile, so that one is kept.");
  });

  it("is no note at all when the browser had nothing to bring", () => {
    expect(importNote({ hadProfile: false, profileFrom: "server", moved: 0 })).toBeNull();
    expect(importNote({ hadProfile: false, profileFrom: null, moved: 0 })).toBeNull();
  });
});

describe("bringing the browser into step with the account", () => {
  it("on first sign-in sends the browser's profile and saved jobs once, and keeps the account's answer", async () => {
    const l = local({ profile: PROFILE, saved: [7, 3, 99] });
    const api = { importBrowser: vi.fn(async () => ({ profile: PROFILE, profile_from: "browser", job_ids: [7, 3], skipped: [99], archived: [12] })) };
    const note = await syncAccount(ADA, api, l);
    expect(l.stored.archived).toEqual([12]);   // the import's answer carries the account's archive
    expect(api.importBrowser).toHaveBeenCalledTimes(1);
    expect(api.importBrowser).toHaveBeenCalledWith(PROFILE, [7, 3, 99], []);
    expect(l.stored).toEqual({ profile: PROFILE, saved: [7, 3], archived: [12], mark: "ada@example.com" });
    expect(note).toBe("Your profile and 2 saved jobs from this browser are now in your account.");
  });

  it("on first sign-in also sends the jobs archived while signed out, and keeps the account's list (HIR-788)", async () => {
    const l = local({ saved: [7], archived: [4, 9] });
    const api = { importBrowser: vi.fn(async () => ({ profile: null, profile_from: null, job_ids: [7], skipped: [], archived: [2, 4, 9] })) };
    await syncAccount(ADA, api, l);
    expect(api.importBrowser).toHaveBeenCalledWith(null, [7], [4, 9]);
    expect(l.stored.archived).toEqual([2, 4, 9]);
  });

  it("on a later load reads the account's copy over the browser's, and sends nothing", async () => {
    const server = { ...PROFILE, skills: ["python", "sql"] };
    const l = local({ profile: PROFILE, saved: [1], mark: "ada@example.com" });
    const api = { importBrowser: vi.fn(), profile: async () => ({ profile: server }), saved: async () => ({ job_ids: [4, 5] }), archived: async () => ({ job_ids: [8] }) };
    expect(await syncAccount(ADA, api, l)).toBeNull();
    expect(api.importBrowser).not.toHaveBeenCalled();
    expect(l.stored.profile).toEqual(server);
    expect(l.stored.saved).toEqual([4, 5]);
    expect(l.stored.archived).toEqual([8]);   // the account's archived jobs (HIR-740)
  });

  it("a profile cleared on another device is cleared here too", async () => {
    const l = local({ profile: PROFILE, saved: [1], mark: "ada@example.com" });
    await syncAccount(ADA, { profile: async () => ({ profile: null }), saved: async () => ({ job_ids: [] }), archived: async () => ({ job_ids: [] }) }, l);
    expect(l.stored.profile).toBeNull();
    expect(l.stored.saved).toEqual([]);
  });

  // HIR-955: Bob's copy, with Ada signed in straight after (no signed-out load between).
  it("another account signed in on this browser is a first sign-in for that account, sent none of the last one's copy", async () => {
    const l = local({ profile: PROFILE, saved: [2], archived: [12], mark: "bob@example.com", search: { city: "berlin", at: 1 }, pending: { profile: null, ops: [{ kind: "saved", id: 3, on: true, n: "x" }] } });
    const api = { importBrowser: vi.fn(async () => ({ profile: null, profile_from: null, job_ids: [], skipped: [], archived: [] })) };
    expect(await syncAccount(ADA, api, l)).toBeNull();
    expect(api.importBrowser).toHaveBeenCalledWith(null, [], []);
    expect(l.search).toBeNull();
    expect(l.stored).toEqual({ profile: null, saved: [], archived: [], mark: "ada@example.com" });
    expect(l.owner()).toBe("ada@example.com");
  });

  it("another account's copy left by a refused profile is not sent to the next account (HIR-955)", async () => {
    const l = local({ profile: PROFILE, saved: [70, 71], owner: "bob@example.com" });
    const api = { importBrowser: vi.fn(async () => ({ profile: null, profile_from: null, job_ids: [], skipped: [], archived: [] })) };
    await syncAccount(ADA, api, l);
    expect(api.importBrowser.mock.calls).toEqual([[null, [], []]]);
    expect(l.stored.saved).toEqual([]);
  });

  it("the same account signing in again after a refused profile offers its own copy again", async () => {
    const l = local({ profile: PROFILE, saved: [5], owner: "ada@example.com" });
    const api = { importBrowser: vi.fn(async (p) => { if (p) throw refused(); return { profile: null, profile_from: null, job_ids: [5], skipped: [] }; }) };
    await syncAccount(ADA, api, l);
    expect(api.importBrowser.mock.calls).toEqual([[PROFILE, [5], []], [null, [5], []]]);
    expect(l.stored.profile).toEqual(PROFILE);
  });

  it("after a refused profile, an un-star and a restore whose send failed are kept and sent, not undone (HIR-958)", async () => {
    const op = (kind, id, on) => ({ kind, id, on, n: `${kind}${id}${on}` });
    const l = local({ profile: PROFILE, saved: [5], archived: [], owner: "ada@example.com",
      pending: { profile: { value: PROFILE, n: "p" }, ops: [op("saved", 6, false), op("archived", 8, false)] } });
    // The account still has 6 saved and 8 archived: the import only adds, so it answers with both.
    const api = { importBrowser: vi.fn(async (p) => { if (p) throw refused(); return { profile: null, profile_from: null, job_ids: [5, 6], archived: [8], skipped: [] }; }) };
    await syncAccount(ADA, api, l);
    expect(l.stored.saved).toEqual([5]);
    expect(l.stored.archived).toEqual([]);
    expect(l.kept.ops.map((o) => [o.kind, o.id, o.on])).toEqual([["saved", 6, false], ["archived", 8, false]]);   // sent once in step
    expect(l.kept.profile).toBeNull();   // already in the copy that was offered
  });

  it("a first sign-in on a browser no account owns keeps nothing from before (HIR-958)", async () => {
    const l = local({ saved: [5], pending: { profile: null, ops: [{ kind: "saved", id: 6, on: false, n: "x" }] } });
    const api = { importBrowser: vi.fn(async () => ({ profile: null, profile_from: null, job_ids: [5], archived: [], skipped: [] })) };
    await syncAccount(ADA, api, l);
    expect(l.kept.ops).toEqual([]);
  });

  it("a profile the account refuses does not keep the saved jobs out, and is not lost", async () => {
    const l = local({ profile: PROFILE, saved: [5] });
    const api = { importBrowser: vi.fn(async (p) => { if (p) throw refused(); return { profile: null, profile_from: null, job_ids: [5], skipped: [] }; }) };
    const note = await syncAccount(ADA, api, l);
    expect(api.importBrowser.mock.calls).toEqual([[PROFILE, [5], []], [null, [5], []]]);
    expect(l.stored.profile).toEqual(PROFILE); // kept in this browser
    expect(l.stored.saved).toEqual([5]);
    expect(l.stored.mark).toBeNull(); // so the next load does not read the empty profile over it
    expect(l.owner()).toBe("ada@example.com"); // but the copy is known to be Ada's (HIR-955)
    expect(note).toBe("1 saved job from this browser is now in your account. Your profile could not be added to your account, so it stays in this browser for now.");
    // The profile drawer reads this to say "Saved in this browser." only (HIR-959).
    expect(profileRefused("ada@example.com", l)).toBe(true);
  });

  it("a refused profile gives way to the account's own, which is then the one kept", async () => {
    const theirs = { ...PROFILE, role: "ML engineer" };
    const l = local({ profile: PROFILE, saved: [] });
    const api = { importBrowser: vi.fn(async (p) => { if (p) throw refused(); return { profile: theirs, profile_from: "server", job_ids: [], skipped: [] }; }) };
    expect(await syncAccount(ADA, api, l)).toBe("Your account already had a profile, so that one is kept.");
    expect(l.stored).toEqual({ profile: theirs, saved: [], archived: [], mark: "ada@example.com" });
    expect(profileRefused("ada@example.com", l)).toBe(false); // the account has a profile
  });

  it("a profile the account took is not reported as refused, nor is another account's copy (HIR-959)", () => {
    expect(profileRefused("ada@example.com", local({ mark: "ada@example.com" }))).toBe(false);
    expect(profileRefused("ada@example.com", local({ owner: "bob@example.com" }))).toBe(false);
    expect(profileRefused("ada@example.com", local())).toBe(false);
    expect(profileRefused(null, local({ owner: "ada@example.com" }))).toBe(false);
  });

  it("any other failure leaves the browser's copy as it was", async () => {
    const l = local({ profile: PROFILE, saved: [5] });
    const api = { importBrowser: async () => { throw Object.assign(new Error("down"), { status: 503 }); } };
    await expect(syncAccount(ADA, api, l)).rejects.toThrow("down");
    expect(l.writes).toEqual([]);
    expect(l.stored.mark).toBeNull();
  });
});

describe("sending each change on to the account", () => {
  afterEach(() => { setSynced(null); setLoading(null); localStorage.clear(); });
  const spy = () => ({ putProfile: vi.fn(async () => ({})), clearProfile: vi.fn(async () => ({})), save: vi.fn(async () => ({})), unsave: vi.fn(async () => ({})) });

  it("sends nothing while no account is in step with this browser", () => {
    const api = spy();
    pushProfile(PROFILE, api); pushProfile(null, api); pushSaved(3, true, api); pushSaved(3, false, api);
    for (const f of Object.values(api)) expect(f).not.toHaveBeenCalled();
  });

  it("signed in, sends a saved profile, a cleared one, a star and an unstar", async () => {
    setSynced("ada@example.com");
    const api = spy();
    pushProfile(PROFILE, api); pushProfile(null, api); pushSaved(3, true, api); pushSaved(4, false, api);
    expect(api.putProfile).toHaveBeenCalledWith(PROFILE);
    expect(api.save).toHaveBeenCalledWith(3);   // the first goes out at once
    await new Promise((r) => setTimeout(r, 0));
    expect(api.clearProfile).toHaveBeenCalledTimes(1);   // the clear once the save is answered (HIR-871)
    expect(api.unsave).toHaveBeenCalledWith(4);   // the next once it has been answered
  });

  it("signed in, sends an archive and a restore; signed out, neither (HIR-740)", async () => {
    const api = { archive: vi.fn(async () => ({})), unarchive: vi.fn(async () => ({})) };
    pushArchived(3, true, api);
    expect(api.archive).not.toHaveBeenCalled();
    setSynced("ada@example.com");
    pushArchived(3, true, api); pushArchived(3, false, api);
    await new Promise((r) => setTimeout(r, 0));
    expect(api.archive).toHaveBeenCalledWith(3);
    expect(api.unarchive).toHaveBeenCalledWith(3);
  });

  it("an Archive and its Undo reach the account in the order made, even when the first is slow", async () => {
    setSynced("ada@example.com");
    const seen = [];
    let answer;
    const api = {
      archive: vi.fn(() => new Promise((r) => { answer = () => { seen.push("archive"); r({}); }; })),
      unarchive: vi.fn(async () => { seen.push("unarchive"); return {}; }),
    };
    pushArchived(7, true, api); pushArchived(7, false, api);
    await new Promise((r) => setTimeout(r, 0));
    expect(api.unarchive).not.toHaveBeenCalled();   // waits for the archive's answer
    answer();
    await new Promise((r) => setTimeout(r, 0));
    expect(seen).toEqual(["archive", "unarchive"]);
  });

  // HIR-871: with two server processes, two profile sends in flight at once can be written
  // in either order, and the account keeps the older one.
  it("profile saves and clears go out one at a time, in the order made, and the last one wins (HIR-871)", async () => {
    setSynced("ada@example.com");
    const tick = () => new Promise((r) => setTimeout(r, 0));
    const held = [];   // the requests the fake server has not answered yet
    const sent = [];
    const hold = (what) => new Promise((r) => { sent.push(what); held.push(() => r({ updated_at: `t${sent.length}` })); });
    const api = { putProfile: vi.fn((p) => hold(p.skills.join(","))), clearProfile: vi.fn(() => hold("clear")) };
    pushProfile(PROFILE, api);
    pushProfile({ ...PROFILE, skills: ["python", "rust"] }, api);
    pushProfile(null, api);
    await tick();
    expect(sent).toEqual(["python"]);   // the first is out; the others wait for its answer
    held.shift()();
    await tick();
    expect(sent).toEqual(["python", "clear"]);   // only the newest waiting change follows
    held.shift()();
    await tick();
    expect(sent).toEqual(["python", "clear"]);
    expect(readPending().profile).toBeNull();
    expect(profileAt()).toBe("t2");
  });

  it("a profile save that fails to send stops the queue, and the next change sends the newest (HIR-871)", async () => {
    setSynced("ada@example.com");
    const tick = () => new Promise((r) => setTimeout(r, 0));
    const api = { putProfile: vi.fn().mockRejectedValueOnce(new Error("offline")).mockResolvedValue({ updated_at: "t1" }), clearProfile: vi.fn(async () => ({ updated_at: null })) };
    pushProfile(PROFILE, api);
    await tick();
    expect(api.putProfile).toHaveBeenCalledTimes(1);   // not retried in a loop
    expect(readPending().profile.value).toEqual(PROFILE);
    pushProfile(null, api);
    await tick();
    expect(api.clearProfile).toHaveBeenCalledTimes(1);
    expect(api.putProfile).toHaveBeenCalledTimes(1);
    expect(readPending().profile).toBeNull();
  });

  // HIR-1026: two open tabs each sent their own profile, so the older could land last. A
  // second copy of this file stands in for the second tab; both share the browser's storage,
  // as two real tabs do (and, as a duplicated tab does, the same sessionStorage: HIR-1057).
  it("with two tabs open, one sends profile changes at a time and the newer profile is the one the account keeps (HIR-1026)", async () => {
    const tick = () => new Promise((r) => setTimeout(r, 0));
    vi.resetModules();
    const other = await import("./accountSync.js");
    let account = null;   // what the server holds: each send is written when it is answered
    const held = [];
    const fakeServer = () => {
      const put = (p) => new Promise((r) => { held.push(() => { account = p.skills.join(","); r({ updated_at: `t${held.length}` }); }); });
      return { putProfile: vi.fn(put), clearProfile: vi.fn() };
    };
    const here = fakeServer();
    const there = fakeServer();
    try {
      setSynced("ada@example.com"); other.setSynced("ada@example.com");
      pushProfile(PROFILE, here);                                            // this tab: the older profile
      other.pushProfile({ ...PROFILE, skills: ["python", "rust"] }, there);  // the other tab, a moment later
      await tick();
      expect(here.putProfile).toHaveBeenCalledTimes(1);
      expect(there.putProfile).not.toHaveBeenCalled();   // the other tab leaves it to the tab sending
      held.at(-1)();   // the older one is answered; the newer one goes next, from the tab sending
      await tick();
      expect(here.putProfile).toHaveBeenCalledTimes(2);
      held.at(-1)();
      await tick();
      expect(account).toBe("python,rust");
      expect(readPending().profile).toBeNull();
      expect(there.putProfile).not.toHaveBeenCalled();
    } finally { other.setSynced(null); }
  });

  it("a tab that left the profile to another tab sends it once that tab has gone quiet (HIR-1026)", async () => {
    vi.useFakeTimers();
    try {
      localStorage.setItem("hiring-radar.account-sending-profile.v1", JSON.stringify({ tab: "other", at: Date.now() }));
      setSynced("ada@example.com");
      const api = { putProfile: vi.fn(async () => ({ updated_at: "t1" })), clearProfile: vi.fn() };
      pushProfile(PROFILE, api);
      await vi.advanceTimersByTimeAsync(PROFILE_RETRY_MS);
      expect(api.putProfile).not.toHaveBeenCalled();   // the other tab is still sending
      await vi.advanceTimersByTimeAsync(CLAIM_MS);       // it closed mid-send: its claim runs out
      expect(api.putProfile).toHaveBeenCalledWith(PROFILE);
      expect(readPending().profile).toBeNull();
    } finally { vi.useRealTimers(); }
  });

  it("a failed send throws nothing, and is kept to send again (HIR-850)", async () => {
    setSynced("ada@example.com");
    const api = { ...spy(), save: vi.fn(async () => { throw new Error("offline"); }) };
    expect(() => pushSaved(3, true, api)).not.toThrow();
    await new Promise((r) => setTimeout(r, 0)); // no unhandled rejection
    expect(readPending().ops.map(({ kind, id, on }) => [kind, id, on])).toEqual([["saved", 3, true]]);
  });

  it("a send the account refuses for the change itself is dropped, and the next still goes (HIR-850)", async () => {
    setSynced("ada@example.com");
    const api = { ...spy(), save: vi.fn(async () => { throw Object.assign(new Error("no such job"), { status: 404 }); }) };
    pushSaved(3, true, api); pushSaved(4, false, api);
    await new Promise((r) => setTimeout(r, 0));
    expect(api.unsave).toHaveBeenCalledWith(4);
    expect(readPending().ops).toEqual([]);
  });

  it("a change made while the account loads is kept, not sent, and goes once it is in step (HIR-850)", async () => {
    setLoading("ada@example.com");
    const api = { ...spy(), archive: vi.fn(async () => ({})) };
    pushSaved(42, true, api); pushArchived(9, true, api); pushProfile(PROFILE, api);
    for (const f of Object.values(api)) expect(f).not.toHaveBeenCalled();
    setLoading(null); setSynced("ada@example.com");
    await sendPending(api);
    expect(api.save).toHaveBeenCalledWith(42);
    expect(api.archive).toHaveBeenCalledWith(9);
    expect(api.putProfile).toHaveBeenCalledWith(PROFILE);
    expect(readPending()).toEqual({ profile: null, ops: [] });
  });

  it("a star stays kept until the account has answered, so a page closed mid-send sends it again (HIR-958)", async () => {
    setSynced("ada@example.com");
    let answer;
    const api = { ...spy(), save: vi.fn(() => new Promise((r) => { answer = r; })) };
    pushSaved(3, true, api);
    pushSaved(4, true, api);   // made while the first is out
    await new Promise((r) => setTimeout(r, 0));
    expect(api.save).toHaveBeenCalledTimes(1);
    expect(readPending().ops.map((o) => o.id)).toEqual([3, 4]);   // the page closing now loses neither
    answer({});
    await new Promise((r) => setTimeout(r, 0));
    expect(api.save.mock.calls).toEqual([[3], [4]]);
    answer({});
    await new Promise((r) => setTimeout(r, 0));
    expect(readPending().ops).toEqual([]);
  });

  it("a star left mid-send by a closed page is sent on the next load (HIR-958)", async () => {
    localStorage.setItem("hiring-radar.account-pending.v1", JSON.stringify({ profile: null, ops: [{ kind: "saved", id: 3, on: true, n: "a" }] }));
    localStorage.setItem("hiring-radar.account-sending.v1", JSON.stringify({ tab: "closed", at: Date.now(), left: true }));
    setSynced("ada@example.com");
    const api = spy();
    await sendPending(api);
    expect(api.save).toHaveBeenCalledWith(3);
    expect(readPending().ops).toEqual([]);
  });

  // HIR-1057: "Duplicate tab" copies sessionStorage, where the sending id used to live, so
  // the copy counted as the same tab and sent at the same time as the original.
  it("a duplicated tab does not send while the original is sending: an Archive and its Undo still land in order (HIR-1057)", async () => {
    const tick = () => new Promise((r) => setTimeout(r, 0));
    const copy = await (vi.resetModules(), import("./accountSync.js"));   // same sessionStorage, as a duplicate has
    let archived = false;
    let answer;
    const here = { archive: vi.fn(() => new Promise((r) => { answer = () => { archived = true; r({}); }; })), unarchive: vi.fn(async () => { archived = false; return {}; }) };
    const there = { archive: vi.fn(async () => { archived = true; return {}; }), unarchive: vi.fn(async () => { archived = false; return {}; }) };
    try {
      setSynced("ada@example.com"); copy.setSynced("ada@example.com");
      pushArchived(7, true, here);           // the original: Archive, still out
      copy.pushArchived(7, false, there);    // the duplicate: Undo
      await tick();
      expect(there.unarchive).not.toHaveBeenCalled();   // left to the tab sending
      answer();
      await tick(); await tick();
      expect(here.unarchive).toHaveBeenCalledWith(7);   // sent after the Archive, by the tab sending
      expect(archived).toBe(false);
      expect(readPending().ops).toEqual([]);
    } finally { copy.setSynced(null); }
  });

  it("a page closed or reloaded mid-send hands its sending over at once, not after it runs out (HIR-1057)", async () => {
    const tick = () => new Promise((r) => setTimeout(r, 0));
    const closing = await (vi.resetModules(), import("./accountSync.js"));
    closing.setSynced("ada@example.com");
    closing.pushSaved(3, true, { save: () => new Promise(() => {}) });   // out when the page goes
    await tick();
    window.dispatchEvent(new Event("pagehide"));
    closing.setSynced(null);
    const reloaded = await (vi.resetModules(), import("./accountSync.js"));
    const api = spy();
    try {
      reloaded.setSynced("ada@example.com");
      await reloaded.sendPending(api);
      expect(api.save).toHaveBeenCalledWith(3);
      expect(readPending().ops).toEqual([]);
    } finally { reloaded.setSynced(null); }
  });

  it("leaves the kept list to another open tab that is sending it, unless that tab has gone quiet (HIR-958)", async () => {
    localStorage.setItem("hiring-radar.account-pending.v1", JSON.stringify({ profile: null, ops: [{ kind: "saved", id: 3, on: true, n: "a" }] }));
    localStorage.setItem("hiring-radar.account-sending.v1", JSON.stringify({ tab: "other", at: Date.now() }));
    setSynced("ada@example.com");
    const api = spy();
    await sendPending(api);
    expect(api.save).not.toHaveBeenCalled();
    expect(readPending().ops.map((o) => o.id)).toEqual([3]);
    localStorage.setItem("hiring-radar.account-sending.v1", JSON.stringify({ tab: "other", at: Date.now() - CLAIM_MS - 1 }));
    await sendPending(api);
    expect(api.save).toHaveBeenCalledWith(3);
    expect(readPending().ops).toEqual([]);
  });

  it("a star left to another tab that was sending is sent once that tab is done or gone, with no new click (HIR-1057)", async () => {
    vi.useFakeTimers();
    try {
      localStorage.setItem("hiring-radar.account-sending.v1", JSON.stringify({ tab: "other", at: Date.now() }));
      setSynced("ada@example.com");
      const api = spy();
      pushSaved(4, true, api);
      await vi.advanceTimersByTimeAsync(RETRY_MS);
      expect(api.save).not.toHaveBeenCalled();   // the other tab is still sending
      localStorage.removeItem("hiring-radar.account-sending.v1");   // it is done
      await vi.advanceTimersByTimeAsync(RETRY_MS);
      expect(api.save).toHaveBeenCalledWith(4);
      expect(readPending().ops).toEqual([]);
      localStorage.setItem("hiring-radar.account-sending.v1", JSON.stringify({ tab: "other", at: Date.now() }));
      pushSaved(5, true, api);
      await vi.advanceTimersByTimeAsync(CLAIM_MS + RETRY_MS);   // it closed mid-send: its claim runs out
      expect(api.save).toHaveBeenCalledWith(5);
      expect(readPending().ops).toEqual([]);
    } finally { vi.useRealTimers(); }
  });

  it("with the browser's storage full, a star and its undo are still sent, in order (HIR-958)", async () => {
    vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => { throw new DOMException("full", "QuotaExceededError"); });
    try {
      setSynced("ada@example.com");
      const api = spy();
      pushSaved(3, true, api); pushSaved(3, false, api);
      await new Promise((r) => setTimeout(r, 0));
      expect(api.save).toHaveBeenCalledWith(3);
      expect(api.unsave).toHaveBeenCalledWith(3);
      expect(api.save.mock.invocationCallOrder[0]).toBeLessThan(api.unsave.mock.invocationCallOrder[0]);
      expect(readPending().ops).toEqual([]);
    } finally { vi.restoreAllMocks(); clearPending(); }
  });

  it("with the browser's storage blocked, a star made while the account loads is still sent once it is in step (HIR-958)", async () => {
    vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => { throw new DOMException("blocked", "SecurityError"); });
    try {
      setLoading("ada@example.com");
      const api = spy();
      pushSaved(42, true, api);
      expect(api.save).not.toHaveBeenCalled();
      expect(readPending().ops.map((o) => o.id)).toEqual([42]);   // laid over the account's copy when it arrives
      setLoading(null); setSynced("ada@example.com");
      await sendPending(api);
      expect(api.save).toHaveBeenCalledWith(42);
    } finally { vi.restoreAllMocks(); clearPending(); }
  });

  it("a signed-out visitor's changes are not kept for any account", () => {
    pushSaved(42, true, spy());
    expect(readPending().ops).toEqual([]);
  });

  it("sends only the fields the account stores", () => {
    expect(toServerProfile({ ...PROFILE, german: true, extra: 1 })).toEqual(PROFILE);
    expect(Object.keys(toServerProfile(PROFILE))).toEqual(FIELDS);
    expect(toServerProfile(null)).toBeNull();
  });
});

describe("changes the account has not taken yet, laid over its copy (HIR-850)", () => {
  afterEach(() => { clearPending(); });
  const op = (kind, id, on) => ({ kind, id, on, n: `${kind}${id}${on}` });

  it("a star clicked while the account loaded survives its copy arriving", async () => {
    const l = local({ saved: [], mark: "ada@example.com", pending: { profile: null, ops: [op("saved", 42, true)] } });
    const api = { profile: async () => ({ profile: null }), saved: async () => ({ job_ids: [] }), archived: async () => ({ job_ids: [] }) };
    await syncAccount(ADA, api, l);
    expect(l.stored.saved).toEqual([42]);
  });

  it("replays stars, archives and the profile in the order made", () => {
    const pending = { profile: { value: PROFILE, n: "p" }, ops: [op("saved", 1, true), op("archived", 1, true), op("saved", 2, false), op("archived", 5, false)] };
    expect(applyPending({ profile: null, saved: [2, 3], archived: [5] }, pending)).toEqual({ profile: PROFILE, saved: [3], archived: [1] });
    expect(applyPending({ profile: PROFILE, saved: [], archived: [7] }, { profile: { value: null, n: "q" }, ops: [op("saved", 7, true)] }))
      .toEqual({ profile: null, saved: [7], archived: [] });
  });

  it("on a first sign-in, a change made during the import is kept over the import's answer", async () => {
    const l = local({ saved: [7], pending: { profile: null, ops: [op("saved", 99, true)] } });
    const api = { importBrowser: vi.fn(async () => {
      l.kept = { profile: null, ops: [...l.kept.ops, op("archived", 7, true)] };   // clicked while the import was out
      return { profile: null, profile_from: null, job_ids: [7], skipped: [], archived: [] };
    }) };
    await syncAccount(ADA, api, l);
    expect(l.stored.saved).toEqual([]);
    expect(l.stored.archived).toEqual([7]);
    expect(l.kept.ops.map((o) => o.id)).toEqual([7]);   // what was kept before went in with the import
  });
});

// HIR-957: a profile kept on the laptop (its save failed, or landed but the tab closed before
// the answer) must not be sent over a newer one saved on the phone. Driven through the real
// browser storage, as a visitor's two visits would be.
describe("a profile kept in this browser and a newer one saved on another device (HIR-957)", () => {
  afterEach(() => { setSynced(null); setLoading(null); clearPending(); localStorage.clear(); });
  const LAPTOP = { ...PROFILE, skills: ["python"] };
  const PHONE = { ...PROFILE, skills: ["python", "rust", "go"] };
  const tick = () => new Promise((r) => setTimeout(r, 0));

  // The laptop's first visit: signed in as Ada, account profile at `t0`, the profile saved
  // in the drawer and sent with `put`; then the tab closes.
  async function laptopVisit(put) {
    localStorage.setItem(MARK, ADA.email);
    await syncAccount(ADA, { profile: async () => ({ profile: PROFILE, updated_at: "t0" }), saved: async () => ({ job_ids: [] }), archived: async () => ({ job_ids: [] }) });
    setSynced(ADA.email);
    storeProfile(LAPTOP);
    pushProfile(LAPTOP, { putProfile: put });
    await tick();
    setSynced(null);   // the tab is closed
  }
  // The laptop opened again: the account's profile is `profile`, saved at `at`.
  async function laptopReturns(profile, at) {
    const api = { profile: async () => ({ profile, updated_at: at }), saved: async () => ({ job_ids: [] }), archived: async () => ({ job_ids: [] }), putProfile: vi.fn(async (p) => ({ profile: p, updated_at: "t9" })) };
    await syncAccount(ADA, api);
    setSynced(ADA.email);
    await sendPending(api);
    return api;
  }
  const failed = async () => { throw new Error("offline"); };
  const neverAnswered = () => new Promise(() => {});   // reached the server, answer never read

  it("a failed save is dropped when the phone has saved since: the phone's profile stays", async () => {
    await laptopVisit(failed);
    expect(readPending().profile.value).toEqual(LAPTOP);
    const api = await laptopReturns(PHONE, "t2");
    expect(api.putProfile).not.toHaveBeenCalled();
    expect(loadProfile()).toEqual(PHONE);
    expect(readPending().profile).toBeNull();
    expect(profileAt()).toBe("t2");
  });

  it("a failed save is still sent when the account has not changed since", async () => {
    await laptopVisit(failed);
    const api = await laptopReturns(PROFILE, "t0");
    expect(api.putProfile).toHaveBeenCalledWith(LAPTOP);
    expect(loadProfile()).toEqual(LAPTOP);
    expect(readPending().profile).toBeNull();
    expect(profileAt()).toBe("t9");   // the account's time for the save it took
  });

  it("a save that landed but whose tab closed first is not sent over the phone's newer profile", async () => {
    await laptopVisit(neverAnswered);
    const api = await laptopReturns(PHONE, "t2");
    expect(api.putProfile).not.toHaveBeenCalled();
    expect(loadProfile()).toEqual(PHONE);
  });

  it("a save that landed but whose tab closed first is not sent again: the account already has it", async () => {
    await laptopVisit(neverAnswered);
    const api = await laptopReturns(LAPTOP, "t1");
    expect(api.putProfile).not.toHaveBeenCalled();
    expect(loadProfile()).toEqual(LAPTOP);
  });

  it("a profile cleared on the phone since is not undone by the laptop's kept one", async () => {
    await laptopVisit(failed);
    const api = await laptopReturns(null, null);
    expect(api.putProfile).not.toHaveBeenCalled();
    expect(loadProfile()).toBeNull();
  });

  it("a second save made before the first was answered is based on the first, once it lands", async () => {
    setSynced(ADA.email);
    let answer;
    const api = { putProfile: vi.fn().mockImplementationOnce(() => new Promise((r) => { answer = r; })).mockImplementation(() => new Promise(() => {})) };
    pushProfile(PROFILE, api);
    pushProfile(LAPTOP, api);
    answer({ profile: PROFILE, updated_at: "t1" });
    await tick();
    expect(readPending().profile).toMatchObject({ value: LAPTOP, base: "t1" });
    expect(profileAt()).toBe("t1");
  });

  // HIR-1057: python is saved, then python+rust; the server writes python, but its answer has
  // not reached the page when it reloads (or another tab loads). The account's profile has moved
  // on, but by this browser's own save, so python+rust must not be dropped for it.
  const RUST = { ...PROFILE, skills: ["python", "rust"] };
  async function savedTwiceFirstUnanswered() {
    let account = { profile: PROFILE, at: "t0" };
    let answer;
    await laptopVisit(async () => ({ profile: PROFILE, updated_at: "t0" }));   // in step at t0
    setSynced(ADA.email);
    const api = { putProfile: vi.fn().mockImplementationOnce((p) => new Promise((r) => { account = { profile: p, at: "t1" }; answer = () => r({ profile: p, updated_at: "t1" }); })).mockImplementation(async (p) => { account = { profile: p, at: "t3" }; return { profile: p, updated_at: "t3" }; }) };
    storeProfile(LAPTOP); pushProfile(LAPTOP, api);
    storeProfile(RUST); pushProfile(RUST, api);
    await tick();
    return { api, account: () => account, answer: () => answer() };
  }

  it("a newer profile waiting behind an unanswered one survives a reload (HIR-1057)", async () => {
    const first = await savedTwiceFirstUnanswered();
    setSynced(null);   // the page reloads
    const api = await laptopReturns(first.account().profile, first.account().at);
    expect(api.putProfile).toHaveBeenCalledWith(RUST);
    expect(loadProfile()).toEqual(RUST);
    expect(readPending().profile).toBeNull();
  });

  it("a newer profile waiting behind an unanswered one survives another tab loading, and is sent (HIR-1057)", async () => {
    const first = await savedTwiceFirstUnanswered();
    vi.resetModules();
    const otherTab = await import("./account.js");
    const otherSync = await import("./accountSync.js");
    const theirs = { profile: async () => ({ profile: first.account().profile, updated_at: first.account().at }), saved: async () => ({ job_ids: [] }), archived: async () => ({ job_ids: [] }), putProfile: vi.fn(async () => ({})) };
    try {
      await otherTab.syncAccount(ADA, theirs);
      expect(readPending().profile).toMatchObject({ value: RUST, base: "t1" });
      expect(loadProfile()).toEqual(RUST);
      first.answer();   // the first tab hears back and sends the newer one
      await tick(); await tick();
      expect(first.account().profile).toEqual(RUST);
      expect(readPending().profile).toBeNull();
    } finally { otherSync.setSynced(null); }
  });

  it("five saves behind one unanswered save: the fifth survives a reload, rebased and sent (HIR-1057)", async () => {
    let account = { profile: PROFILE, at: "t0" };
    await laptopVisit(async () => ({ profile: PROFILE, updated_at: "t0" }));
    setSynced(ADA.email);
    const taps = ["rust", "sql", "docker", "aws", "go"].map((_, i, all) => ({ ...PROFILE, skills: ["python", ...all.slice(0, i + 1)] }));
    const put = vi.fn().mockImplementationOnce((p) => new Promise(() => { account = { profile: p, at: "t1" }; }));
    for (const p of taps) { storeProfile(p); pushProfile(p, { putProfile: put }); }
    await tick();
    expect(put).toHaveBeenCalledTimes(1);
    setSynced(null);   // the page reloads; the first save has landed, its answer unread
    const api = await laptopReturns(account.profile, account.at);
    expect(api.putProfile).toHaveBeenCalledWith(taps[4]);
    expect(loadProfile()).toEqual(taps[4]);
    expect(readPending().profile).toBeNull();
  });

  // The profile in flight is not always the first saved on its base: here it is the second.
  const TAPS = ["rust", "sql", "docker", "aws", "go"].map((_, i, all) => ({ ...PROFILE, skills: ["python", ...all.slice(0, i + 1)] }));
  it("two saves while the account loads, the newest sent and unanswered, three more saves: the last survives a reload, rebased and sent (HIR-1057)", async () => {
    let account = { profile: PROFILE, at: "t0" };
    await laptopVisit(async () => ({ profile: PROFILE, updated_at: "t0" }));
    setLoading(ADA.email);   // the next visit, its account still loading
    for (const p of TAPS.slice(0, 2)) { storeProfile(p); pushProfile(p); }
    const put = vi.fn().mockImplementationOnce((p) => new Promise(() => { account = { profile: p, at: "t1" }; }));
    const slow = { profile: async () => ({ profile: PROFILE, updated_at: "t0" }), saved: async () => ({ job_ids: [] }), archived: async () => ({ job_ids: [] }), putProfile: put };
    expect(await syncAccount(ADA, slow)).toBeNull();
    setLoading(null); setSynced(ADA.email);
    sendPending(slow);   // never answers
    await tick();
    for (const p of TAPS.slice(2)) { storeProfile(p); pushProfile(p, slow); }
    await tick();
    expect(put.mock.calls).toEqual([[TAPS[1]]]);
    expect(account.profile).toEqual(TAPS[1]);
    setSynced(null);   // the page reloads; the sent save has landed, its answer unread
    const api = await laptopReturns(account.profile, account.at);
    expect(api.putProfile.mock.calls).toEqual([[TAPS[4]]]);
    expect(loadProfile()).toEqual(TAPS[4]);
    expect(readPending().profile).toBeNull();
  });

  it("a save that fails on no connection, the next sent and unanswered, three more saves: the last survives a reload, rebased and sent (HIR-1057)", async () => {
    let account = { profile: PROFILE, at: "t0" };
    await laptopVisit(async () => ({ profile: PROFILE, updated_at: "t0" }));
    setSynced(ADA.email);
    const put = vi.fn().mockImplementationOnce(failed).mockImplementationOnce((p) => new Promise(() => { account = { profile: p, at: "t1" }; }));
    storeProfile(TAPS[0]); pushProfile(TAPS[0], { putProfile: put });
    await tick();   // the first send has failed; it stays kept and sending stops
    for (const p of TAPS.slice(1)) { storeProfile(p); pushProfile(p, { putProfile: put }); }
    await tick();
    expect(put.mock.calls).toEqual([[TAPS[0]], [TAPS[1]]]);
    setSynced(null);   // the page reloads; the second save has landed, its answer unread
    const api = await laptopReturns(account.profile, account.at);
    expect(api.putProfile.mock.calls).toEqual([[TAPS[4]]]);
    expect(loadProfile()).toEqual(TAPS[4]);
    expect(readPending().profile).toBeNull();
  });

  it("a profile replaced before it was ever sent is not taken for this browser's own save (HIR-1057)", async () => {
    // Two edits while loading: the first was never sent. The phone meanwhile saved that very
    // profile; the kept edit was not made on top of the phone's save, so it is dropped and told.
    await laptopVisit(async () => ({ profile: PROFILE, updated_at: "t0" }));
    setLoading(ADA.email);
    for (const p of TAPS.slice(0, 2)) { storeProfile(p); pushProfile(p); }
    const api = { profile: async () => ({ profile: TAPS[0], updated_at: "t2" }), saved: async () => ({ job_ids: [] }), archived: async () => ({ job_ids: [] }), putProfile: vi.fn(async () => ({})) };
    const note = await syncAccount(ADA, api);
    setLoading(null); setSynced(ADA.email);
    await sendPending(api);
    expect(api.putProfile).not.toHaveBeenCalled();
    expect(loadProfile()).toEqual(TAPS[0]);
    expect(note).toBe(EDIT_DROPPED);
  });

  it("a newer profile waiting behind an unanswered one is still dropped when another device saved after it (HIR-1057)", async () => {
    await savedTwiceFirstUnanswered();
    setSynced(null);
    const api = await laptopReturns(PHONE, "t2");
    expect(api.putProfile).not.toHaveBeenCalled();
    expect(loadProfile()).toEqual(PHONE);
  });

  // HIR-1057: the phone saved python+rust since the laptop's last visit; on the laptop, sql is
  // added in the moment before the account loads. It must not overwrite the phone's change, and
  // must not vanish without a word.
  it("a profile edit made while the account loads, after the phone changed it, is not sent over it, and the visitor is told (HIR-1057)", async () => {
    await laptopVisit(async () => ({ profile: LAPTOP, updated_at: "t1" }));   // the laptop's last visit: in step at t1
    setLoading(ADA.email);   // the next visit, its account still loading
    const SQL = { ...LAPTOP, skills: ["python", "sql"] };
    storeProfile(SQL); pushProfile(SQL);
    const PHONE_NOW = { ...PROFILE, skills: ["python", "rust"] };
    const api = { profile: async () => ({ profile: PHONE_NOW, updated_at: "t2" }), saved: async () => ({ job_ids: [] }), archived: async () => ({ job_ids: [] }), putProfile: vi.fn(async () => ({})) };
    const note = await syncAccount(ADA, api);
    setLoading(null); setSynced(ADA.email);
    await sendPending(api);
    expect(api.putProfile).not.toHaveBeenCalled();
    expect(loadProfile()).toEqual(PHONE_NOW);
    expect(note).toBe(EDIT_DROPPED);
  });

  it("a profile edit made while the account loads is sent, with no note, when nothing changed elsewhere (HIR-1057)", async () => {
    await laptopVisit(async () => ({ profile: LAPTOP, updated_at: "t1" }));
    setLoading(ADA.email);
    const SQL = { ...LAPTOP, skills: ["python", "sql"] };
    storeProfile(SQL); pushProfile(SQL);
    const api = { profile: async () => ({ profile: LAPTOP, updated_at: "t1" }), saved: async () => ({ job_ids: [] }), archived: async () => ({ job_ids: [] }), putProfile: vi.fn(async (p) => ({ profile: p, updated_at: "t3" })) };
    const note = await syncAccount(ADA, api);
    setLoading(null); setSynced(ADA.email);
    await sendPending(api);
    expect(api.putProfile).toHaveBeenCalledWith(SQL);
    expect(note).toBeNull();
  });

  it("an edit made while loading that was then sent is not reported as lost on a later load (HIR-1057)", async () => {
    await laptopVisit(async () => ({ profile: LAPTOP, updated_at: "t1" }));
    setLoading(ADA.email);
    const SQL = { ...LAPTOP, skills: ["python", "sql"] };
    pushProfile(SQL);
    setLoading(null); setSynced(ADA.email);
    sendPending({ putProfile: () => new Promise(() => {}) });   // reached the server, answer never read
    await tick();
    setSynced(null);   // the tab is closed; the phone saves after it
    const api = { profile: async () => ({ profile: PHONE, updated_at: "t2" }), saved: async () => ({ job_ids: [] }), archived: async () => ({ job_ids: [] }) };
    expect(await syncAccount(ADA, api)).toBeNull();
    expect(loadProfile()).toEqual(PHONE);
  });

  it("a profile saved during the first sign-in's import is kept and sent, and stays kept on the next load", async () => {
    setLoading(ADA.email);
    const api = {
      importBrowser: vi.fn(async () => { pushProfile(LAPTOP, api); return { profile: PROFILE, updated_at: "t1", profile_from: "server", job_ids: [], skipped: [], archived: [] }; }),
      putProfile: vi.fn(async () => { throw new Error("offline"); }),
    };
    await syncAccount(ADA, api);
    expect(loadProfile()).toEqual(LAPTOP);
    expect(readPending().profile).toMatchObject({ value: LAPTOP, base: "t1" });
    setLoading(null);
    setSynced(null);   // its send failed and the tab closed; the account is unchanged
    const again = await laptopReturns(PROFILE, "t1");
    expect(again.putProfile).toHaveBeenCalledWith(LAPTOP);
  });

  it("drops only a kept profile made on another account profile than the one now there (pure)", () => {
    const kept = { profile: { value: PROFILE, n: "p", base: "t0" }, ops: [] };
    expect(withoutStaleProfile(kept, "t0")).toBe(kept);
    expect(withoutStaleProfile(kept, "t2").profile).toBeNull();
    expect(withoutStaleProfile(kept, null).profile).toBeNull();
    expect(withoutStaleProfile({ profile: { value: PROFILE, n: "q" }, ops: [] }, null).profile).not.toBeNull();   // kept before times were kept, account still empty
    expect(withoutStaleProfile({ profile: { value: PROFILE, n: "q" }, ops: [] }, "t0").profile).toBeNull();
  });

  // HIR-1167 (889-1): Tab B reads the old profile while its saved-jobs read is slow; Tab A
  // saves rust, sql, go. Tab B's stale read must not drop go or rewind the browser to python.
  it("with two tabs open, a waiting edit survives a slow load in the second tab that read an older profile (HIR-1167)", async () => {
    const SQL = { ...PROFILE, skills: ["python", "rust", "sql"] };
    const GO = { ...PROFILE, skills: ["python", "rust", "sql", "go"] };
    let account = { profile: PROFILE, at: "t0" };
    await laptopVisit(async () => ({ profile: PROFILE, updated_at: "t0" }));   // in step at t0
    setSynced(ADA.email);

    vi.resetModules();
    const tabB = await import("./account.js");
    const tabBSync = await import("./accountSync.js");
    let finishSaved;
    const tabBApi = {
      profile: async () => ({ profile: PROFILE, updated_at: "t0" }),
      saved: () => new Promise((r) => { finishSaved = () => r({ job_ids: [] }); }),
      archived: async () => ({ job_ids: [] }),
    };

    let finishSql;
    const tabAApi = {
      putProfile: vi.fn()
        .mockImplementationOnce(async (p) => { account = { profile: p, at: "t1" }; return { profile: p, updated_at: "t1" }; })
        .mockImplementationOnce((p) => new Promise((r) => { account = { profile: p, at: "t2" }; finishSql = () => r({ profile: p, updated_at: "t2" }); }))
        .mockImplementationOnce(async (p) => { account = { profile: p, at: "t3" }; return { profile: p, updated_at: "t3" }; }),
    };

    try {
      const syncingB = tabB.syncAccount(ADA, tabBApi);
      await tick();   // Tab B has read t0, waiting on saved()

      storeProfile(RUST); pushProfile(RUST, tabAApi);
      await tick();   // rust lands at t1
      storeProfile(SQL); pushProfile(SQL, tabAApi);
      await tick();   // sql is in flight (server at t2, response unread)
      storeProfile(GO); pushProfile(GO, tabAApi);   // go waits behind sql

      finishSaved();
      const note = await syncingB;
      expect(note).toBeNull();
      expect(loadProfile()).toEqual(GO);
      expect(readPending().profile?.value).toEqual(GO);

      finishSql();
      await tick(); await tick();
      expect(account).toEqual({ profile: GO, at: "t3" });
      expect(loadProfile()).toEqual(GO);
      expect(profileAt()).toBe("t3");
      expect(readPending().profile).toBeNull();
    } finally { tabBSync.setSynced(null); tabBSync.setLoading(null); }
  });

  it("a profile cleared in one tab while a second tab's load is slow is not resurrected by the second tab's stale read (HIR-1167)", async () => {
    await laptopVisit(async () => ({ profile: PROFILE, updated_at: "t0" }));
    setSynced(ADA.email);

    vi.resetModules();
    const tabB = await import("./account.js");
    const tabBSync = await import("./accountSync.js");
    let finishSaved;
    const tabBApi = {
      profile: async () => ({ profile: PROFILE, updated_at: "t0" }),
      saved: () => new Promise((r) => { finishSaved = () => r({ job_ids: [] }); }),
      archived: async () => ({ job_ids: [] }),
    };
    const tabAApi = { clearProfile: vi.fn(async () => ({ profile: null, updated_at: null })) };

    try {
      const syncingB = tabB.syncAccount(ADA, tabBApi);
      await tick();
      storeProfile(null); pushProfile(null, tabAApi);
      await tick();
      finishSaved();
      expect(await syncingB).toBeNull();
      expect(loadProfile()).toBeNull();
      expect(profileAt()).toBeNull();
    } finally { tabBSync.setSynced(null); tabBSync.setLoading(null); }
  });

  // HIR-1167 (889-2): Tab B reads the account at t0 while its load is slow, Tab A's rust save
  // lands at t1, and sql is added in Tab B while loading. No other device was involved: sql
  // must survive and be sent, with no "another device" note.
  it("with two tabs open, an edit made in the loading tab after the first tab's save lands survives without blaming another device (HIR-1167)", async () => {
    const SQL = { ...PROFILE, skills: ["python", "rust", "sql"] };
    let account = { profile: PROFILE, at: "t0" };
    await laptopVisit(async () => ({ profile: PROFILE, updated_at: "t0" }));
    setSynced(ADA.email);

    vi.resetModules();
    const tabB = await import("./account.js");
    const tabBSync = await import("./accountSync.js");
    let finishSaved;
    const tabBApi = {
      profile: async () => ({ profile: PROFILE, updated_at: "t0" }),
      saved: () => new Promise((r) => { finishSaved = () => r({ job_ids: [] }); }),
      archived: async () => ({ job_ids: [] }),
      putProfile: vi.fn(async (p) => { account = { profile: p, at: "t2" }; return { profile: p, updated_at: "t2" }; }),
    };
    const tabAApi = {
      putProfile: vi.fn(async (p) => { account = { profile: p, at: "t1" }; return { profile: p, updated_at: "t1" }; }),
    };

    try {
      tabBSync.setLoading(ADA.email);
      const syncingB = tabB.syncAccount(ADA, tabBApi);
      await tick();   // Tab B has read t0, still loading

      storeProfile(RUST); pushProfile(RUST, tabAApi);
      await tick();   // Tab A's rust save lands at t1

      // User adds sql in Tab B while Tab B is still loading.
      storeProfile(SQL); tabBSync.pushProfile(SQL, tabBApi);

      finishSaved();
      const note = await syncingB;
      expect(note).toBeNull();
      expect(loadProfile()).toEqual(SQL);
      tabBSync.setLoading(null); tabBSync.setSynced(ADA.email);
      await tabBSync.sendPending(tabBApi);
      expect(tabBApi.putProfile).toHaveBeenCalledWith(SQL);
      expect(account).toEqual({ profile: SQL, at: "t2" });
      expect(loadProfile()).toEqual(SQL);
      expect(readPending().profile).toBeNull();
    } finally { tabBSync.setSynced(null); tabBSync.setLoading(null); }
  });

  it("an edit made while loading is still dropped with the another-device note when another device saved after this browser's tab did (HIR-1167)", async () => {
    const SQL = { ...PROFILE, skills: ["python", "rust", "sql"] };
    await laptopVisit(async () => ({ profile: PROFILE, updated_at: "t0" }));
    setSynced(ADA.email);

    vi.resetModules();
    const tabB = await import("./account.js");
    const tabBSync = await import("./accountSync.js");
    let finishProfile;
    const tabBApi = {
      profile: () => new Promise((r) => { finishProfile = () => r({ profile: PHONE, updated_at: "t2" }); }),
      saved: async () => ({ job_ids: [] }),
      archived: async () => ({ job_ids: [] }),
      putProfile: vi.fn(async () => ({})),
    };
    const tabAApi = {
      putProfile: vi.fn(async (p) => ({ profile: p, updated_at: "t1" })),
    };

    try {
      tabBSync.setLoading(ADA.email);
      const syncingB = tabB.syncAccount(ADA, tabBApi);
      await tick();

      // Tab A saves rust -> t1; then the phone saves PHONE -> t2; user adds sql in Tab B on t1.
      storeProfile(RUST); pushProfile(RUST, tabAApi);
      await tick();
      storeProfile(SQL); tabBSync.pushProfile(SQL, tabBApi);

      finishProfile();
      const note = await syncingB;
      expect(note).toBe(EDIT_DROPPED);
      expect(loadProfile()).toEqual(PHONE);
      tabBSync.setLoading(null); tabBSync.setSynced(ADA.email);
      await tabBSync.sendPending(tabBApi);
      expect(tabBApi.putProfile).not.toHaveBeenCalled();
    } finally { tabBSync.setSynced(null); tabBSync.setLoading(null); }
  });
});
