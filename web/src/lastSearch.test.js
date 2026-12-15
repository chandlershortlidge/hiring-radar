// @vitest-environment jsdom
// HIR-793: the last search, without the page. What a stored search opens, what it refuses,
// and how the browser's copy and the account's are kept in step (the newer wins). The page
// itself, driven as a visitor would, is in lastSearch.page.test.jsx.
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { bareHome, readSearch, restore, sameSearch, searchOf, writeSearch } from "./lastSearch.js";
import { syncLastSearch } from "./account.js";
import { pushLastSearch, setSynced } from "./accountSync.js";
import { HOME } from "./routes.js";

const MINE = { seniorities: ["junior", "mid", "unstated"], german: "not_required", degree: "any", production: "any", window: "open", text: "" };
const WINDOWS = ["open", "30d", "90d", "all"];
const SORTS = ["newest", "oldest", "reposts", "company", "match"];
const berlin = { ...HOME, view: "city", place: "berlin", family: "ai-engineer", tab: "market", jobId: 42 };
const search = (over = {}) => ({ ...searchOf(berlin, { ...MINE, seniorities: ["junior"], query: "OpenAI" }, MINE, "company", 1000), ...over });

beforeEach(() => localStorage.clear());

describe("the address the last search is restored at", () => {
  it("is the bare main address only: a link to a page, or / with a query, is not", () => {
    expect(bareHome({ pathname: "/", search: "" })).toBe(true);
    expect(bareHome({ pathname: "/berlin", search: "" })).toBe(false);
    expect(bareHome({ pathname: "/", search: "?ref=x" })).toBe(false);
  });
});

describe("a stored search", () => {
  it("keeps the page's address without the open job, the menus, the search box and the sort", () => {
    const s = search();
    expect(s.path).toBe("/berlin/ai-engineer/market");
    expect(s.menus.seniorities).toEqual(["junior"]);
    expect(s.query).toBe("OpenAI");
    expect(s.sort).toBe("company");
  });

  it("opens the same city, role, tab, menus, search box and sort", () => {
    const r = restore(search(), MINE, WINDOWS, SORTS);
    expect(r.route).toMatchObject({ view: "city", place: "berlin", family: "ai-engineer", tab: "market", jobId: null });
    expect(r.menus.seniorities).toEqual(["junior"]);
    expect(r.query).toBe("OpenAI");
    expect(r.sort).toBe("company");
  });

  it("opens a comparison of cities too", () => {
    const r = restore(search({ path: "/compare/berlin+munich" }), MINE, WINDOWS, SORTS);
    expect(r.route).toMatchObject({ view: "compare", cities: ["Berlin", "Munich"] });
  });

  it("opens nothing when its address is no longer a city we collect, or is the home page", () => {
    expect(restore(search({ path: "/atlantis" }), MINE, WINDOWS, SORTS)).toBeNull();
    expect(restore(search({ path: "/" }), MINE, WINDOWS, SORTS)).toBeNull();
    expect(restore(null, MINE, WINDOWS, SORTS)).toBeNull();
  });

  it("drops a value the page no longer offers for the profile's own", () => {
    const r = restore(search({ menus: { ...MINE, window: "7d", german: "fluent" }, sort: "salary" }), MINE, WINDOWS, SORTS);
    expect(r.menus.window).toBe("open");
    expect(r.menus.german).toBe("not_required");
    expect(r.sort).toBeNull();
  });

  it("gives way to the profile's menus when the profile changed since", () => {
    const withGerman = { ...MINE, german: "any" };
    const r = restore(search(), withGerman, WINDOWS, SORTS);
    expect(r.menus).toEqual(withGerman);
    expect(r.route.place).toBe("berlin");
  });

  it("is read back as written, and a broken one reads as none", () => {
    writeSearch(search());
    expect(readSearch()).toEqual(search());
    localStorage.setItem("hiring-radar.lastSearch.v1", "{not json");
    expect(readSearch()).toBeNull();
    writeSearch(null);
    expect(readSearch()).toBeNull();
  });

  it("is the same search whatever its time", () => {
    expect(sameSearch(search(), search({ at: 5 }))).toBe(true);
    expect(sameSearch(search(), search({ query: "" }))).toBe(false);
    expect(sameSearch(search(), search({ path: "/munich" }))).toBe(false);
  });
});

// A stand-in for the browser's copy and the account's.
function sides(mine, theirs) {
  const local = { stored: mine, search: () => local.stored, writeSearch: vi.fn((s) => { local.stored = s; }) };
  const api = { lastSearch: vi.fn(async () => ({ search: theirs })), putLastSearch: vi.fn(async () => ({})) };
  return { local, api };
}

describe("keeping the account's last search in step", () => {
  it("brings the account's newer search into this browser (another device's)", async () => {
    const { local, api } = sides(search({ at: 1 }), search({ path: "/munich", at: 2 }));
    await syncLastSearch(api, local);
    expect(local.stored.path).toBe("/munich");
    expect(api.putLastSearch).not.toHaveBeenCalled();
  });

  it("sends this browser's newer search to the account", async () => {
    const { local, api } = sides(search({ at: 3 }), search({ path: "/munich", at: 2 }));
    await syncLastSearch(api, local);
    expect(api.putLastSearch).toHaveBeenCalledWith(search({ at: 3 }));
    expect(local.writeSearch).not.toHaveBeenCalled();
  });

  it("fills a new device from the account, and an empty account from this browser", async () => {
    let s = sides(null, search());
    await syncLastSearch(s.api, s.local);
    expect(s.local.stored).toEqual(search());
    s = sides(search(), null);
    await syncLastSearch(s.api, s.local);
    expect(s.api.putLastSearch).toHaveBeenCalledWith(search());
  });

  it("moves nothing when both hold the same time, or neither has one", async () => {
    for (const [a, b] of [[search(), search()], [null, null]]) {
      const { local, api } = sides(a, b);
      await syncLastSearch(api, local);
      expect(local.writeSearch).not.toHaveBeenCalled();
      expect(api.putLastSearch).not.toHaveBeenCalled();
    }
  });
});

describe("sending the last search on to the account", () => {
  beforeEach(() => vi.useFakeTimers());
  afterEach(() => { vi.useRealTimers(); setSynced(null); });

  it("signed out, sends nothing", () => {
    const api = { putLastSearch: vi.fn(async () => ({})) };
    pushLastSearch(search(), api, 100);
    vi.advanceTimersByTime(1000);
    expect(api.putLastSearch).not.toHaveBeenCalled();
  });

  it("signed in, sends only the latest, once the clicks have stopped", () => {
    setSynced("ada@example.com");
    const api = { putLastSearch: vi.fn(async () => ({})) };
    pushLastSearch(search({ at: 1 }), api, 100);
    vi.advanceTimersByTime(50);
    pushLastSearch(search({ at: 2 }), api, 100);
    vi.advanceTimersByTime(50);
    expect(api.putLastSearch).not.toHaveBeenCalled();
    vi.advanceTimersByTime(100);
    expect(api.putLastSearch).toHaveBeenCalledTimes(1);
    expect(api.putLastSearch).toHaveBeenCalledWith(search({ at: 2 }));
  });

  it("drops a waiting search when the visitor signs out first", () => {
    setSynced("ada@example.com");
    const api = { putLastSearch: vi.fn(async () => ({})) };
    pushLastSearch(search(), api, 100);
    setSynced(null);
    vi.advanceTimersByTime(200);
    expect(api.putLastSearch).not.toHaveBeenCalled();
  });
});
