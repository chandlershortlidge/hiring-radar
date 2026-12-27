// @vitest-environment jsdom
// HIR-833, driven through the whole page with a stand-in server: numbers on one page that
// a visitor reads as one set. The city picker said "Frankfurt 72" over a list of 82 jobs:
// it counted open jobs only, before any filter, and "All of Germany" added the German
// cities up, so a job posted for Berlin and Munich counted twice. And the chart moved
// nothing when words were typed in "Words in the posting", while the job count did.
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { act } from "react";
import { createRoot } from "react-dom/client";
import App, { TEXT_NOT_IN_CHART } from "./App.jsx";

globalThis.IS_REACT_ACT_ENVIRONMENT = true;

// The stats header's open-only numbers: never what the picker shows any more.
const STATS = { open_by_city: { Berlin: 280, Munich: 40, Frankfurt: 72 }, open_by_family_city: {}, last_updated: null };
// What the list holds per place under the filters asked; a job in Berlin and Munich makes
// "All of Germany" 600, one less than Berlin + Munich + Frankfurt.
const placesFor = (u) => (u.searchParams.get("seniority") === "senior"
  ? { by_place: { Berlin: 34, Munich: 5, Frankfurt: 9 }, total: 47 }
  : { by_place: { Berlin: 537, Munich: 2, Frankfurt: 82, "Remote (EU)": 78 }, total: 620 });

let root, host, asked;
const reply = (url) => {
  const u = new URL(url, "http://x");
  asked.push(u.pathname + u.search);
  if (u.pathname === "/api/stats") return STATS;
  if (u.pathname === "/api/taxonomy") return { version: 1, skills: [] };
  if (u.pathname === "/api/skills") return { total: 280, skills: [], city_totals: {} };
  if (u.pathname === "/api/jobs/places") return placesFor(u);
  if (u.pathname === "/api/jobs/counts") return { total: 537, all: 537, options: { seniorities: {}, german: {}, degree: {}, production: {}, window: {} } };
  if (u.pathname === "/api/jobs") return { jobs: [], total: 537 };
  if (u.pathname === "/api/auth/state") return { enabled: false };
  return { reason: "few_jobs", risers: [], fallers: [] };
};
const settle = () => act(async () => { await new Promise((r) => setTimeout(r, 300)); });
const click = async (el) => { act(() => el.click()); await settle(); };
const mount = async (path) => {
  window.history.pushState(null, "", path);
  host = document.createElement("div"); document.body.appendChild(host); root = createRoot(host);
  act(() => root.render(<App />));
  await settle();
};
const openPicker = () => click(host.querySelector(".picker .qb-btn"));
const pickerNumber = (name) => [...host.querySelectorAll(".pop-opt")]
  .find((o) => o.querySelector(".nm").textContent.replace(" ✓", "") === name)?.querySelector(".n").textContent;

beforeEach(() => {
  asked = [];
  localStorage.clear(); sessionStorage.clear();
  vi.stubGlobal("fetch", async (url) => ({ ok: true, json: async () => reply(url) }));
  vi.spyOn(window, "scrollTo").mockImplementation(() => {});
});
afterEach(() => { act(() => root.unmount()); host.remove(); vi.unstubAllGlobals(); vi.restoreAllMocks(); });

describe("the city picker on the Berlin page", () => {
  beforeEach(() => mount("/berlin"));

  it("shows what the job list holds in each place, closed-or-not jobs included, not the open count", async () => {
    await openPicker();
    expect(pickerNumber("Berlin")).toBe("537");
    expect(pickerNumber("Frankfurt")).toBe("82");
    expect(pickerNumber("Remote (EU)")).toBe("78");
    // asked as the list asks: currently open jobs by default (HIR-1316)
    const ask = new URLSearchParams(asked.filter((a) => a.startsWith("/api/jobs/places")).at(-1).split("?")[1]);
    expect(ask.get("window")).toBe("open");
    expect(host.querySelector(".pop-cols").textContent).toBe("all jobs");
  });

  it("counts a job posted for two German cities once under All of Germany", async () => {
    await openPicker();
    expect(pickerNumber("All of Germany")).toBe("620");
    const ask = new URLSearchParams(asked.filter((a) => a.startsWith("/api/jobs/places")).at(-1).split("?")[1]);
    expect(ask.getAll("city")).toEqual(["Berlin", "Hamburg", "Frankfurt", "Munich"]);
  });

  it("follows the page's filters, and says so above the numbers", async () => {
    await click(host.querySelector('.qchip[aria-label^="Seniority:"]'));
    await click([...host.querySelectorAll(".qopt")].find((b) => b.querySelector(".t").textContent === "Senior"));
    await openPicker();
    expect(pickerNumber("Berlin")).toBe("34");
    expect(pickerNumber("All of Germany")).toBe("47");
    expect(host.querySelector(".pop-cols").textContent).toBe("jobs matching your filters");
  });

  // HIR-1060: "&" alone is ignored by the search, so it filters nothing and the label says so.
  it("still says all jobs when only symbols are typed in the posting search", async () => {
    await click(host.querySelector('.qchip[aria-label^="More filters:"]'));
    const input = host.querySelector("#jd");
    const setter = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value").set;
    await act(async () => { setter.call(input, "&"); input.dispatchEvent(new Event("input", { bubbles: true })); });
    await settle();
    expect(host.querySelector(".qcount b").textContent).toBe("537 jobs");
    await openPicker();
    expect(host.querySelector(".pop-cols").textContent).toBe("all jobs");
  });
});

describe("the Skill demand chart with words typed in the posting search", () => {
  it("says the posting search narrows the job list, not the chart", async () => {
    await mount("/berlin/market");
    expect(host.querySelector(".chart").textContent).not.toContain(TEXT_NOT_IN_CHART);
    await click(host.querySelector('.qchip[aria-label^="More filters:"]'));
    const input = host.querySelector("#jd");
    const setter = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value").set;
    await act(async () => { setter.call(input, "kubernetes"); input.dispatchEvent(new Event("input", { bubbles: true })); });
    await settle();
    expect(host.querySelector(".chart").textContent).toContain(TEXT_NOT_IN_CHART);
  });
  // HIR-1060: "&" alone is ignored by the search, so it narrows nothing and the note is wrong.
  it("says nothing when only symbols are typed, which the search ignores", async () => {
    await mount("/berlin/market");
    await click(host.querySelector('.qchip[aria-label^="More filters:"]'));
    const input = host.querySelector("#jd");
    const setter = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value").set;
    await act(async () => { setter.call(input, "&"); input.dispatchEvent(new Event("input", { bubbles: true })); });
    await settle();
    expect(host.querySelector(".chart").textContent).not.toContain(TEXT_NOT_IN_CHART);
  });
});

// HIR-883: a company typed in the Jobs tab's search stayed on when the visitor opened Skill
// demand, narrowing the job counts there while the chart covered every job, and that tab
// had no search box to show it or clear it.
describe("a company search typed on Jobs, then Skill demand opened", () => {
  const lastCountsAsk = () => new URLSearchParams(asked.filter((a) => a.startsWith("/api/jobs/counts")).at(-1).split("?")[1]);
  const tab = (name) => [...host.querySelectorAll(".tabs a")].find((a) => a.textContent === name);

  it("says the search is on and the chart ignores it, and clears it from that tab", async () => {
    await mount("/berlin");
    const input = host.querySelector("#q");
    const setter = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value").set;
    await act(async () => { setter.call(input, "siemens"); input.dispatchEvent(new Event("input", { bubbles: true })); });
    await settle();
    expect(lastCountsAsk().get("q")).toBe("siemens");

    await click(tab("Skill demand"));
    expect(window.location.pathname).toBe("/berlin/market");
    expect(host.querySelector("#q")).toBeNull(); // no search box on this tab
    const note = host.querySelector(".search-note");
    expect(note.textContent).toContain("“siemens”");
    expect(note.textContent).toContain("the search doesn't narrow this chart");
    expect(note.textContent).not.toContain("every job"); // the other filters still narrow it (HIR-1059)
    // the chart itself was never asked for the company
    expect(asked.filter((a) => a.startsWith("/api/skills")).every((a) => !a.includes("siemens"))).toBe(true);

    await click([...note.querySelectorAll("button")].find((b) => b.textContent === "Clear search"));
    expect(host.querySelector(".search-note")).toBeNull();
    expect(lastCountsAsk().get("q")).toBeNull();

    // back on Jobs the box is empty too
    await click(tab("Jobs"));
    expect(host.querySelector("#q").value).toBe("");
  });

  it("shows nothing about a search when none was typed", async () => {
    await mount("/berlin/market");
    expect(host.querySelector(".search-note")).toBeNull();
  });
});
