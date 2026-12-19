// @vitest-environment jsdom
// HIR-954: on Compare cities the chart covers every city in one request, so adding a city,
// removing one, or pressing Back between two comparisons did not change what the chart
// asks for. The page still wiped the old chart on each move, and nothing asked again:
// "Loading the chart…" stayed for good. Each move must redraw the chart with exactly one
// request. Driven through the whole page with a stand-in server that records every request.
import { afterEach, describe, expect, it, vi } from "vitest";
import { act, startTransition } from "react";
import { createRoot } from "react-dom/client";
import App from "./App.jsx";

globalThis.IS_REACT_ACT_ENVIRONMENT = true;

const SKILLS = { total: 10, city_totals: { Berlin: 5, Munich: 3, Hamburg: 2 }, skills: [
  { skill_id: "python", display: "Python", count: 8, pct: 0.8, by_city: {} },
  { skill_id: "sql", display: "SQL", count: 5, pct: 0.5, by_city: {} },
] };
const TAXONOMY = { version: 1, skills: [{ id: "python", display: "Python" }, { id: "sql", display: "SQL" }] };

let root, host, asked;
const reply = (url) => {
  const u = new URL(url, "http://x");
  asked.push(u.pathname + u.search);
  if (u.pathname === "/api/stats") return { open_by_city: { Berlin: 50, Munich: 30, Hamburg: 20 }, open_by_family_city: {}, last_updated: null };
  if (u.pathname === "/api/taxonomy") return TAXONOMY;
  if (u.pathname === "/api/skills") return SKILLS;
  if (u.pathname === "/api/skills/related") return { total: 10, selected_count: 8, skills: [] };
  if (u.pathname === "/api/jobs/counts") return { total: 10, all: 10, options: {} };
  if (u.pathname === "/api/jobs") return { jobs: [], total: 10 };
  return { reason: "few_jobs", risers: [], fallers: [] };
};
const settle = () => act(async () => { await new Promise((r) => setTimeout(r, 300)); });
const chartAsks = () => asked.filter((a) => a === "/api/skills" || a.startsWith("/api/skills?")).length;
const click = async (el) => { act(() => el.click()); await settle(); };
const loading = () => host.textContent.includes("Loading the chart");
const tokens = () => [...host.querySelectorAll(".cmp-cities .token")].map((t) => t.textContent.trim());

const open = async (path) => {
  asked = [];
  localStorage.clear(); sessionStorage.clear();
  vi.stubGlobal("fetch", async (url) => ({ ok: true, json: async () => reply(url) }));
  vi.spyOn(window, "scrollTo").mockImplementation(() => {});
  window.history.pushState(null, "", path);
  host = document.createElement("div"); document.body.appendChild(host); root = createRoot(host);
  act(() => root.render(<App />));
  await settle();
  expect(loading()).toBe(false);
};
afterEach(() => { act(() => root.unmount()); host.remove(); vi.unstubAllGlobals(); vi.restoreAllMocks(); });

const addCity = async (name) => {
  await click(host.querySelector(".cmp-cities .qb-btn"));
  await click([...host.querySelectorAll(".pop-opt")].find((o) => o.querySelector(".nm").textContent === name));
};

describe("the Compare cities chart", () => {
  it("stays drawn without a redundant request when a city is added", async () => {
    await open("/compare/berlin+munich");
    const before = chartAsks();
    await addCity("Hamburg");
    expect(tokens()).toEqual(["Berlin", "Munich", "Hamburg"]);
    expect(chartAsks()).toBe(before);
    expect(loading()).toBe(false);
  });

  it("stays drawn without a redundant request when one of three cities is removed", async () => {
    await open("/compare/berlin+munich+hamburg");
    const before = chartAsks();
    await click(host.querySelector('[aria-label="Remove Hamburg from the comparison"]'));
    expect(tokens()).toEqual(["Berlin", "Munich"]);
    expect(chartAsks()).toBe(before);
    expect(loading()).toBe(false);
  });

  it("stays drawn without a redundant request when Back returns to the previous comparison", async () => {
    await open("/compare/berlin+munich");
    await addCity("Hamburg");
    const before = chartAsks();
    act(() => window.history.back());
    await settle();
    expect(tokens()).toEqual(["Berlin", "Munich"]);
    expect(chartAsks()).toBe(before);
    expect(loading()).toBe(false);
  });

  // HIR-1114: the robot visitor's compare check failed about 1 visit in 10. The page copied
  // the city and compare mode into its filters while drawing, and React drops a change made
  // while drawing when an earlier, less urgent change to the same state is still waiting:
  // the filters went back to the city page's (one city, compare off) with the address on
  // the comparison, and the chart said "Loading the chart…" for good. On the live site the
  // waiting change was the job list passing its search box on to the filters a quarter
  // second after it drew, just as the Compare cities tab was clicked. Here that change is
  // made non-urgent on purpose (a transition), so the click is always drawn first.
  it("is drawn when Compare cities is clicked while a less urgent change to the filters waits", async () => {
    await open("/berlin");
    const box = host.querySelector("#q");
    const setValue = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value").set;
    const later = globalThis.setTimeout;
    let clicked;
    const done = new Promise((r) => { clicked = r; });
    // The search box's quarter-second wait: its change goes in as a transition, and the
    // click follows in the same moment, before React draws either.
    vi.spyOn(globalThis, "setTimeout").mockImplementation((fn, ms, ...rest) => later(ms !== 250 ? fn : () => {
      startTransition(() => fn(...rest));
      [...host.querySelectorAll(".tabs a")].find((a) => a.textContent === "Compare cities").click();
      clicked();
    }, ms));
    act(() => { setValue.call(box, "kestrel"); box.dispatchEvent(new Event("input", { bubbles: true })); });
    // React's own timing from here, not act()'s: act() draws every waiting change together.
    globalThis.IS_REACT_ACT_ENVIRONMENT = false;
    try {
      await done;
      await new Promise((r) => later(r, 500));
    } finally {
      globalThis.IS_REACT_ACT_ENVIRONMENT = true;
    }
    expect(window.location.pathname).toMatch(/^\/compare\//);
    expect(loading()).toBe(false);
    expect(host.querySelector(".chart .bars")).not.toBeNull();
  });
});
