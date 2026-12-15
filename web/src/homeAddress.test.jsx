// HIR-595, revised by HIR-793. Until 13 Dec the main address always opened the home page:
// a returning visitor who had last looked at a city used to be sent straight to it, and
// Chandler found that confusing. On 13 Dec he reversed it: "/" opens the visitor's last
// search (lastSearch.js; the whole flow is in lastSearch.page.test.jsx). What stays: the
// city remembered for the picker's "Recent" group is not a search, so on its own it still
// opens the home page and leaves the address at "/".
//
// Renders the page the way the browser's first paint does, as App.test.jsx does: the
// stand-in window has the address bar, a history to catch a rewrite of it, and storage
// holding a remembered city and recent places.
import { describe, it, expect, beforeEach, afterEach, vi } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";
import App from "./App.jsx";
import { pushRecent, readRecent, writeLast } from "./lastPlace.js";
import { searchOf } from "./lastSearch.js";
import { HOME } from "./routes.js";

let store;
let history;

beforeEach(() => {
  store = {};
  history = { replaceState: vi.fn(), pushState: vi.fn() };
  vi.stubGlobal("window", {
    location: { pathname: "/", search: "", hash: "" },
    history,
    localStorage: {
      getItem: (k) => (k in store ? store[k] : null),
      setItem: (k, v) => { store[k] = String(v); },
    },
  });
});

afterEach(() => vi.unstubAllGlobals());

describe("the main address with only a Recent city remembered, no last search", () => {
  beforeEach(() => {
    writeLast("san-francisco", "ai-engineer");
    pushRecent("san-francisco");
  });

  it("shows the home page, not the remembered city", () => {
    const html = renderToStaticMarkup(<App />);
    expect(html).toContain('class="hero"');
  });

  it("leaves the address at /", () => {
    renderToStaticMarkup(<App />);
    expect(history.replaceState).not.toHaveBeenCalled();
    expect(history.pushState).not.toHaveBeenCalled();
  });
});

describe("the main address with a last search remembered (HIR-793)", () => {
  it("draws that search's city page, not the home page", () => {
    const menus = { seniorities: [], german: "any", degree: "any", production: "any", window: "open", text: "" };
    store["hiring-radar.lastSearch.v1"] = JSON.stringify(searchOf({ ...HOME, view: "city", place: "munich", family: null }, menus, menus, null, 1));
    const html = renderToStaticMarkup(<App />);
    expect(html).not.toContain('class="hero"');
    expect(html).toContain("Munich");
  });
});

describe("the picker's Recent places", () => {
  it("still fill: the three most recent, newest first, no repeats", () => {
    for (const p of ["berlin", "munich", "berlin", "hamburg", "san-francisco"]) pushRecent(p);
    expect(readRecent()).toEqual(["san-francisco", "hamburg", "berlin"]);
  });
});
