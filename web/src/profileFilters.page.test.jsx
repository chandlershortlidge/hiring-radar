// @vitest-environment jsdom
// HIR-671 (spec §7), driven through the whole page with a stand-in server: the profile sets
// the filters, a change lasts for the visit and follows the visitor to another city, a new
// tab starts over from the profile, and saving a profile with German shows the jobs that
// require it.
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { act } from "react";
import { createRoot } from "react-dom/client";
import App from "./App.jsx";

globalThis.IS_REACT_ACT_ENVIRONMENT = true;

const PROFILE_KEY = "hiring-radar.profile.v2";
const juniorMid = { role: "AI engineer", seniority: ["junior", "mid"], languages: ["English"], degree: "", degree_field: "", production: false, skills: [] };
const COUNTS = { total: 98, all: 143, options: { seniorities: { junior: 20, mid: 50, senior: 40, unstated: 33 }, german: { any: 143, not_required: 120 },
  degree: {}, production: {}, window: {} } };

let root, host, asked;
const reply = (url) => {
  const u = new URL(url, "http://x");
  asked.push(u.pathname + u.search);
  if (u.pathname === "/api/stats") return { open_by_city: { Berlin: 50, Munich: 40 }, open_by_family_city: {}, last_updated: null };
  if (u.pathname === "/api/taxonomy") return { version: 1, skills: [] };
  if (u.pathname === "/api/skills") return { total: 0, skills: [], city_totals: {} };
  if (u.pathname === "/api/jobs/counts") return COUNTS;
  if (u.pathname === "/api/jobs") return { jobs: [], total: 98 };
  return { reason: "few_jobs", risers: [], fallers: [] };
};
const settle = () => act(async () => { await new Promise((r) => setTimeout(r, 300)); });
const lastJobs = () => new URLSearchParams(asked.filter((a) => a.startsWith("/api/jobs?")).at(-1).split("?")[1]);
const chip = (name) => host.querySelector(`.qchip[aria-label^="${name}:"]`);
const option = (words) => [...host.querySelectorAll(".qopt")].find((b) => b.querySelector(".t").textContent === words);
const click = async (el) => { act(() => el.click()); await settle(); };
const go = async (path) => { act(() => { window.history.pushState(null, "", path); window.dispatchEvent(new PopStateEvent("popstate")); }); await settle(); };
const mount = async (path) => {
  window.history.pushState(null, "", path);
  host = document.createElement("div"); document.body.appendChild(host); root = createRoot(host);
  act(() => root.render(<App />));
  await settle();
};
const unmount = () => { act(() => root.unmount()); host.remove(); };

beforeEach(() => {
  asked = [];
  localStorage.clear(); sessionStorage.clear();
  localStorage.setItem(PROFILE_KEY, JSON.stringify(juniorMid));
  vi.stubGlobal("fetch", async (url) => ({ ok: true, json: async () => reply(url) }));
  vi.spyOn(window, "scrollTo").mockImplementation(() => {});
});
afterEach(() => { if (host?.isConnected) unmount(); vi.unstubAllGlobals(); vi.restoreAllMocks(); });

describe("the Berlin page with a Junior + Mid, English-only profile", () => {
  beforeEach(() => mount("/berlin"));

  it("asks for the profile's levels and hides German-required jobs", () => {
    const p = lastJobs();
    expect(p.getAll("seniority")).toEqual(["junior", "mid", "unstated"]);
    expect(p.get("german")).toBe("not_required");
    expect(p.get("degree")).toBe("any");
    expect(chip("Seniority").textContent).toBe("Junior + Mid▾");
    expect(chip("Language").textContent).toBe("English▾");
  });

  it("reads 'N of M jobs' in the query row and a plain filtered count under the tabs", () => {
    expect(host.querySelector(".qb-right .qcount").textContent).toBe("98 of 143 jobs · show all");
    expect(host.querySelector(".jobs-head.city h2").textContent).toBe("98 jobs");
  });

  it("puts no filters in the page address", () => {
    expect(window.location.pathname).toBe("/berlin");
    expect(window.location.search).toBe("");
  });

  it("keeps a change through a move to Munich, and a reload of this tab, but not a new tab", async () => {
    await click(chip("Seniority"));
    for (const w of ["Junior", "Mid", "Not stated", "Senior"]) await click(option(w));
    expect(lastJobs().getAll("seniority")).toEqual(["senior"]);
    await go("/munich");
    expect(lastJobs().get("city")).toBe("Munich");
    expect(lastJobs().getAll("seniority")).toEqual(["senior"]);
    expect(chip("Seniority").textContent).toBe("Senior▾");
    unmount();                         // a reload in the same tab
    await mount("/munich");
    expect(chip("Seniority").textContent).toBe("Senior▾");
    unmount(); sessionStorage.clear(); // the site opened again in a new tab
    await mount("/munich");
    expect(chip("Seniority").textContent).toBe("Junior + Mid▾");
    expect(lastJobs().getAll("seniority")).toEqual(["junior", "mid", "unstated"]);
  });

  it("shows the German-required jobs once German is added to the profile", async () => {
    act(() => {
      localStorage.setItem(PROFILE_KEY, JSON.stringify({ ...juniorMid, languages: ["English", "German"] }));
      window.dispatchEvent(new StorageEvent("storage", { key: PROFILE_KEY }));
    });
    await settle();
    expect(lastJobs().get("german")).toBe("any");
    expect(chip("Language").textContent).toBe("English, German▾");
  });

  it("'show all' clears the menus for the visit and leaves the profile as it was", async () => {
    await click(host.querySelector(".qcount button"));
    expect(lastJobs().getAll("seniority")).toEqual([]);
    expect(lastJobs().get("german")).toBe("any");
    expect(JSON.parse(localStorage.getItem(PROFILE_KEY)).seniority).toEqual(["junior", "mid"]);
  });
});

describe("without a profile", () => {
  it("filters nothing and offers to add one", async () => {
    localStorage.clear();
    asked = [];
    await mount("/berlin");
    expect(lastJobs().getAll("seniority")).toEqual([]);
    expect(lastJobs().get("german")).toBe("any");
    expect(chip("Seniority").textContent).toBe("Any level▾");
  });
});

describe("the home page with a profile", () => {
  it("starts the job family on the profile's role", async () => {
    localStorage.setItem(PROFILE_KEY, JSON.stringify({ ...juniorMid, role: "Data scientist" }));
    await mount("/");
    expect(host.querySelector("#qb-family").value).toBe("data-scientist");
  });
});
