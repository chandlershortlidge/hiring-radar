// @vitest-environment jsdom
// HIR-873: the skill chart and the related-skills list were asked for again on every
// filter change, even ones they never send: each settled keystroke in the job list's
// search box, and (for the chart) each skill picked. Identical requests, and if one of
// them failed a working chart turned into "The chart could not be loaded". Driven
// through the whole page with a stand-in server that records every request.
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { act } from "react";
import { createRoot } from "react-dom/client";
import App from "./App.jsx";

globalThis.IS_REACT_ACT_ENVIRONMENT = true;

const SKILLS = { total: 10, city_totals: {}, skills: [
  { skill_id: "python", display: "Python", count: 8, pct: 0.8 },
  { skill_id: "sql", display: "SQL", count: 5, pct: 0.5 },
] };
const TAXONOMY = { version: 1, skills: [{ id: "python", display: "Python" }, { id: "sql", display: "SQL" }] };

let root, host, asked;
const reply = (url) => {
  const u = new URL(url, "http://x");
  asked.push(u.pathname + u.search);
  if (u.pathname === "/api/stats") return { open_by_city: { Berlin: 50 }, open_by_family_city: {}, last_updated: null };
  if (u.pathname === "/api/taxonomy") return TAXONOMY;
  if (u.pathname === "/api/skills") return SKILLS;
  if (u.pathname === "/api/skills/related") return { total: 10, selected_count: 8, skills: [] };
  if (u.pathname === "/api/jobs/counts") return { total: 10, all: 10, options: {} };
  if (u.pathname === "/api/jobs") return { jobs: [], total: 10 };
  return { reason: "few_jobs", risers: [], fallers: [] };
};
const settle = () => act(async () => { await new Promise((r) => setTimeout(r, 300)); });
const sent = (path) => asked.filter((a) => a === path || a.startsWith(`${path}?`));
const type = async (el, value) => {
  const setValue = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value").set;
  act(() => { setValue.call(el, value); el.dispatchEvent(new Event("input", { bubbles: true })); });
  await settle();
};
const click = async (el) => { act(() => el.click()); await settle(); };

beforeEach(async () => {
  asked = [];
  localStorage.clear(); sessionStorage.clear();
  vi.stubGlobal("fetch", async (url) => ({ ok: true, json: async () => reply(url) }));
  vi.spyOn(window, "scrollTo").mockImplementation(() => {});
  window.history.pushState(null, "", "/berlin");
  host = document.createElement("div"); document.body.appendChild(host); root = createRoot(host);
  act(() => root.render(<App />));
  await settle();
});
afterEach(() => { act(() => root.unmount()); host.remove(); vi.unstubAllGlobals(); vi.restoreAllMocks(); });

const addSkill = async (name) => {
  await click(host.querySelector(".chip-add"));
  await click([...host.querySelectorAll(".pop-row")].find((b) => b.querySelector(".name").textContent === name));
};

describe("the Berlin page's chart and related-skills requests", () => {
  it("are not sent again while the job search is typed", async () => {
    const chart = sent("/api/skills").length;
    expect(chart).toBeGreaterThan(0);
    for (const q of ["o", "op", "ope", "open"]) await type(host.querySelector("#q"), q);
    // The search did reach the job list, so the typing was real.
    expect(sent("/api/jobs").at(-1)).toContain("q=open");
    expect(sent("/api/skills")).toHaveLength(chart);
  });

  it("does not ask for the chart again when a skill is picked; related skills are asked once", async () => {
    const chart = sent("/api/skills").length;
    await addSkill("Python");
    expect(sent("/api/skills")).toHaveLength(chart);
    const related = sent("/api/skills/related");
    expect(related).toHaveLength(1);
    expect(related[0]).toContain("skill=python");
    for (const q of ["o", "op", "ope", "open"]) await type(host.querySelector("#q"), q);
    expect(sent("/api/skills/related")).toHaveLength(1);
  });

  it("asks for the chart again when a filter it sends changes", async () => {
    const chart = sent("/api/skills").length;
    await click(host.querySelector('.qchip[aria-label^="Seniority:"]'));
    await click([...host.querySelectorAll(".qopt")].find((b) => b.querySelector(".t").textContent === "Senior"));
    expect(sent("/api/skills").length).toBe(chart + 1);
    expect(sent("/api/skills").at(-1)).toContain("seniority=senior");
  });
});
