// @vitest-environment jsdom
// HIR-954: on Compare cities the chart covers every city in one request, so adding a city,
// removing one, or pressing Back between two comparisons did not change what the chart
// asks for. The page still wiped the old chart on each move, and nothing asked again:
// "Loading the chart…" stayed for good. Each move must redraw the chart with exactly one
// request. Driven through the whole page with a stand-in server that records every request.
import { afterEach, describe, expect, it, vi } from "vitest";
import { act } from "react";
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
  it("is drawn again, with one request, when a city is added", async () => {
    await open("/compare/berlin+munich");
    const before = chartAsks();
    await addCity("Hamburg");
    expect(tokens()).toEqual(["Berlin", "Munich", "Hamburg"]);
    expect(chartAsks()).toBe(before + 1);
    expect(loading()).toBe(false);
  });

  it("is drawn again, with one request, when one of three cities is removed", async () => {
    await open("/compare/berlin+munich+hamburg");
    const before = chartAsks();
    await click(host.querySelector('[aria-label="Remove Hamburg from the comparison"]'));
    expect(tokens()).toEqual(["Berlin", "Munich"]);
    expect(chartAsks()).toBe(before + 1);
    expect(loading()).toBe(false);
  });

  it("is drawn again, with one request, when Back returns to the previous comparison", async () => {
    await open("/compare/berlin+munich");
    await addCity("Hamburg");
    const before = chartAsks();
    act(() => window.history.back());
    await settle();
    expect(tokens()).toEqual(["Berlin", "Munich"]);
    expect(chartAsks()).toBe(before + 1);
    expect(loading()).toBe(false);
  });
});
