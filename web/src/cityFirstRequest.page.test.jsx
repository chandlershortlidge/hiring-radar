// @vitest-environment jsdom
// HIR-856. A city page used to open with its filters on no city and no job family, and set
// them a moment later from the address. By then the job list, the chart and the counts had
// already asked the server for every city's jobs, then thrown the answers away. "View jobs"
// on the home page did the same. Every request on these paths must carry the city.
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { act } from "react";
import { createRoot } from "react-dom/client";
import App from "./App.jsx";

globalThis.IS_REACT_ACT_ENVIRONMENT = true;

const PROFILE_KEY = "hiring-radar.profile.v2";
const mid = { role: "AI engineer", seniority: ["mid"], languages: ["English"], degree: "", degree_field: "", production: false, skills: [] };
const COUNTS = { total: 0, all: 0, options: { seniorities: {}, german: {}, degree: {}, production: {}, window: {} } };
// The requests whose answer depends on the city: the job list, the chart and the counts.
const CITY_SCOPED = ["/api/jobs", "/api/skills", "/api/jobs/counts"];

let root, host, asked;
const reply = (url) => {
  const u = new URL(url, "http://x");
  asked.push(u);
  if (u.pathname === "/api/stats") return { open_by_city: { Berlin: 50, Munich: 40 }, open_by_family_city: {}, last_updated: null };
  if (u.pathname === "/api/taxonomy") return { version: 1, skills: [] };
  if (u.pathname === "/api/skills") return { total: 0, skills: [], city_totals: {} };
  if (u.pathname === "/api/jobs/counts") return COUNTS;
  if (u.pathname === "/api/jobs") return { jobs: [], total: 0 };
  if (u.pathname === "/api/auth/state") return { enabled: false };
  return { reason: "few_jobs", risers: [], fallers: [] };
};
const settle = () => act(async () => { await new Promise((r) => setTimeout(r, 300)); });
const scoped = () => asked.filter((u) => CITY_SCOPED.includes(u.pathname));
const mount = async (path) => {
  window.history.pushState(null, "", path);
  asked = [];
  host = document.createElement("div"); document.body.appendChild(host); root = createRoot(host);
  act(() => root.render(<App />));
  await settle();
};

beforeEach(() => {
  localStorage.clear(); sessionStorage.clear();
  localStorage.setItem(PROFILE_KEY, JSON.stringify(mid));
  vi.stubGlobal("fetch", async (url) => ({ ok: true, json: async () => reply(url) }));
  vi.spyOn(window, "scrollTo").mockImplementation(() => {});
});
afterEach(() => { act(() => root.unmount()); host.remove(); vi.unstubAllGlobals(); vi.restoreAllMocks(); });

describe("opening a city page", () => {
  it("asks only for that city and family", async () => {
    await mount("/berlin/ai-engineer");
    const sent = scoped();
    expect(sent.map((u) => u.pathname).sort()).toEqual([...CITY_SCOPED].sort());
    for (const u of sent) {
      expect(u.searchParams.getAll("city"), u.href).toEqual(["Berlin"]);
      expect(u.searchParams.getAll("family"), u.href).toEqual(["ai-engineer"]);
    }
  });
});

describe('pressing "View jobs" on the home page', () => {
  it("loads only account state and picker counts on a first visit", async () => {
    localStorage.clear();
    await mount("/");
    expect(asked.map((u) => u.pathname + u.search).sort()).toEqual([
      "/api/auth/state",
      "/api/jobs/places?city=Berlin&city=Hamburg&city=Frankfurt&city=Munich&family=ai-engineer&requirement=required&window=open&german=any&production=any&degree=any",
    ]);
  });

  it("asks only for the chosen city and family", async () => {
    await mount("/");
    expect(host.querySelector(".hero")).not.toBeNull();
    expect(asked.map((u) => u.pathname).sort()).toEqual(["/api/auth/state", "/api/jobs/places"]);
    asked = [];
    const go = [...host.querySelectorAll("button")].find((b) => b.textContent.startsWith("Find jobs"));
    act(() => go.click());
    await settle();
    expect(window.location.pathname).not.toBe("/");
    expect(asked.filter((u) => u.pathname === "/api/taxonomy")).toHaveLength(1);
    expect(asked.filter((u) => u.pathname === "/api/stats")).toHaveLength(1);
    expect(asked.filter((u) => u.pathname === "/api/jobs/places")).toHaveLength(0);
    const sent = scoped();
    expect(sent.length).toBeGreaterThan(0);
    for (const u of sent) {
      expect(u.searchParams.getAll("city").length, u.href).toBeGreaterThan(0);
      expect(u.searchParams.getAll("family"), u.href).toEqual(["ai-engineer"]);
    }
    // One request each: nothing asked first under the home page's filters and thrown away.
    expect(sent.map((u) => u.pathname).sort()).toEqual([...CITY_SCOPED].sort());
  });
});
