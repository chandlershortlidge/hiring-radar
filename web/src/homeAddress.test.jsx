// HIR-595: the main address always opens the home page. Before, a returning visitor who
// had last looked at a city was sent straight to it (/ became /san-francisco/ai-engineer);
// Chandler found that confusing. The way back to a recent city is the picker's "Recent"
// group, which must still fill.
//
// Renders the page the way the browser's first paint does, as App.test.jsx does: the
// stand-in window has the address bar, a history to catch a rewrite of it, and storage
// holding a remembered city and recent places.
import { describe, it, expect, beforeEach, afterEach, vi } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";
import App from "./App.jsx";
import { pushRecent, readRecent, writeLast } from "./lastPlace.js";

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

describe("the main address with a city remembered in the browser", () => {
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

describe("the picker's Recent places", () => {
  it("still fill: the three most recent, newest first, no repeats", () => {
    for (const p of ["berlin", "munich", "berlin", "hamburg", "san-francisco"]) pushRecent(p);
    expect(readRecent()).toEqual(["san-francisco", "hamburg", "berlin"]);
  });
});
