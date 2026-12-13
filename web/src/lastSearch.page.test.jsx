// @vitest-environment jsdom
// HIR-793, driven through the whole page with a stand-in server: coming back to the site's
// main address opens the last search (city, role, tab, menus, search box, sort), a first
// visit still opens the home page, the logo still goes home, and a link to a page opens
// exactly that page with the receiver's own profile, never their remembered filters.
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { act } from "react";
import { createRoot } from "react-dom/client";
import App from "./App.jsx";
import { LAST_SEARCH, writeSearch } from "./lastSearch.js";

globalThis.IS_REACT_ACT_ENVIRONMENT = true;

const PROFILE_KEY = "hiring-radar.profile.v2";
const SEARCH_KEY = "hiring-radar.lastSearch.v1";
const juniorMid = { role: "AI engineer", seniority: ["junior", "mid"], languages: ["English"], degree: "", degree_field: "", production: false, skills: [] };
const COUNTS = { total: 98, all: 143, options: { seniorities: {}, german: {}, degree: {}, production: {}, window: {} } };

let root, host, asked;
const reply = (url) => {
  const u = new URL(url, "http://x");
  asked.push(u.pathname + u.search);
  if (u.pathname === "/api/stats") return { open_by_city: { Berlin: 50, Munich: 40 }, open_by_family_city: {}, last_updated: null };
  if (u.pathname === "/api/taxonomy") return { version: 1, skills: [] };
  if (u.pathname === "/api/skills") return { total: 0, skills: [], city_totals: {} };
  if (u.pathname === "/api/jobs/counts") return COUNTS;
  if (u.pathname === "/api/jobs") return { jobs: [], total: 98 };
  if (u.pathname === "/api/auth/state") return { enabled: false };
  return { reason: "few_jobs", risers: [], fallers: [] };
};
const settle = () => act(async () => { await new Promise((r) => setTimeout(r, 300)); });
const last = (prefix) => new URLSearchParams(asked.filter((a) => a.startsWith(prefix)).at(-1).split("?")[1]);
const chip = (name) => host.querySelector(`.qchip[aria-label^="${name}:"]`);
const option = (words) => [...host.querySelectorAll(".qopt")].find((b) => b.querySelector(".t").textContent === words);
const tab = (words) => [...host.querySelectorAll("a, button")].find((b) => b.textContent.trim() === words);
const sortBox = () => [...host.querySelectorAll("select")].find((s) => [...s.options].some((o) => o.value === "company"));
const click = async (el) => { act(() => el.click()); await settle(); };
const mount = async (path) => {
  window.history.pushState(null, "", path);
  asked = [];
  host = document.createElement("div"); document.body.appendChild(host); root = createRoot(host);
  act(() => root.render(<App />));
  await settle();
};
const unmount = () => { act(() => root.unmount()); host.remove(); };
// The tab is closed and the site opened again later: a new visit.
const reopen = async (path) => { unmount(); sessionStorage.clear(); await mount(path); };

beforeEach(() => {
  localStorage.clear(); sessionStorage.clear();
  localStorage.setItem(PROFILE_KEY, JSON.stringify(juniorMid));
  vi.stubGlobal("fetch", async (url) => ({ ok: true, json: async () => reply(url) }));
  vi.spyOn(window, "scrollTo").mockImplementation(() => {});
});
afterEach(() => { if (host?.isConnected) unmount(); vi.unstubAllGlobals(); vi.restoreAllMocks(); });

// Berlin / AI engineer / Junior / company-A–Z / Skill demand, as the ticket's check reads.
async function searchBerlinJuniorSkillDemand() {
  await mount("/berlin/ai-engineer");
  await click(chip("Seniority"));
  await click(option("Mid"));            // Junior + Mid + Not stated → Junior + Not stated
  await click(option("Not stated"));    // → Junior
  expect(chip("Seniority").textContent).toBe("Junior▾");
  act(() => { const s = sortBox(); s.value = "company"; s.dispatchEvent(new Event("change", { bubbles: true })); });
  await settle();
  await click(tab("Skill demand"));
  expect(window.location.pathname).toBe("/berlin/ai-engineer/market");
}

describe("coming back to the main address", () => {
  it("opens the last search: same city, role, tab, filters and sort", async () => {
    await searchBerlinJuniorSkillDemand();
    await reopen("/");
    expect(host.querySelector(".hero")).toBeNull();
    expect(window.location.pathname).toBe("/berlin/ai-engineer/market");
    expect(chip("Seniority").textContent).toBe("Junior▾");
    expect(last("/api/skills?").get("city")).toBe("Berlin");
    expect(last("/api/skills?").getAll("seniority")).toEqual(["junior"]);
    await click(tab("Jobs"));
    expect(sortBox().value).toBe("company");
  });

  it("brings back the company-or-title search", async () => {
    await mount("/berlin");
    const box = host.querySelector('input[type="search"]');
    act(() => {
      Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value").set.call(box, "OpenAI");
      box.dispatchEvent(new Event("input", { bubbles: true }));
    });
    await settle();
    expect(last("/api/jobs?").get("q")).toBe("OpenAI");
    await reopen("/");
    expect(window.location.pathname).toBe("/berlin");
    expect(last("/api/jobs?").get("q")).toBe("OpenAI");
    expect(host.querySelector('input[type="search"]').value).toBe("OpenAI");
  });

  it("is the home page on a first visit, with nothing remembered", async () => {
    await mount("/");
    expect(host.querySelector(".hero")).not.toBeNull();
    expect(window.location.pathname).toBe("/");
    expect(localStorage.getItem(SEARCH_KEY)).toBeNull();
    await click([...host.querySelectorAll(".hero button")].find((b) => /view jobs/i.test(b.textContent)));
    const picked = window.location.pathname;
    expect(picked).not.toBe("/");
    await reopen("/");                  // the first search is remembered from then on
    expect(window.location.pathname).toBe(picked);
  });

  it("still lets the logo go to the home page, and a city be picked from there", async () => {
    await searchBerlinJuniorSkillDemand();
    await reopen("/");
    await click(host.querySelector("a.home"));
    expect(host.querySelector(".hero")).not.toBeNull();
    expect(window.location.pathname).toBe("/");
    await click([...host.querySelectorAll(".hero button")].find((b) => /view jobs/i.test(b.textContent)));
    expect(host.querySelector(".hero")).toBeNull();
    const picked = window.location.pathname;
    expect(picked).not.toBe("/");
    await reopen("/");                  // the city picked from home is the last search now
    expect(window.location.pathname).toBe(picked);
  });

  it("does not start a search from a link opened and left as it was", async () => {
    await mount("/munich");
    await reopen("/");
    expect(host.querySelector(".hero")).not.toBeNull();
  });
});

describe("a link to a page", () => {
  it("opens its own city and role with the profile's filters, not the remembered ones", async () => {
    await searchBerlinJuniorSkillDemand();
    await reopen("/munich/data-scientist");
    expect(window.location.pathname).toBe("/munich/data-scientist");
    expect(last("/api/jobs?").get("city")).toBe("Munich");
    expect(chip("Seniority").textContent).toBe("Junior + Mid▾");
    expect(last("/api/jobs?").getAll("seniority")).toEqual(["junior", "mid", "unstated"]);
  });
});

describe("a search brought in from another device after the page opened", () => {
  const munich = { path: "/munich", menus: { seniorities: ["senior"], german: "not_required", degree: "any", production: "any", window: "open", text: "" },
    from: { seniorities: ["junior", "mid", "unstated"], german: "not_required", degree: "any", production: "any", window: "open", text: "" }, query: "", sort: null, at: 5 };
  const arrive = async () => { act(() => { writeSearch(munich); window.dispatchEvent(new Event(LAST_SEARCH)); }); await settle(); };

  it("replaces the home page the visitor has not touched yet", async () => {
    await mount("/");
    await arrive();
    expect(window.location.pathname).toBe("/munich");
    expect(chip("Seniority").textContent).toBe("Senior▾");
  });

  it("leaves the page alone once the visitor has moved on", async () => {
    await mount("/");
    await click(host.querySelector("a.home"));
    await arrive();
    expect(window.location.pathname).toBe("/");
    expect(host.querySelector(".hero")).not.toBeNull();
  });

  it("leaves a link to a page alone", async () => {
    await mount("/berlin");
    await arrive();
    expect(window.location.pathname).toBe("/berlin");
  });
});
