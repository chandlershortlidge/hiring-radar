// @vitest-environment jsdom
// HIR-1161: "← Back" on /about-the-data must return to the exact page the visitor came
// from — including /jobs/:id via "How the match works", and direct-opened city, comparison,
// Skill demand, and open-job pages via the footer link.
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { act } from "react";
import { createRoot } from "react-dom/client";
import App from "./App.jsx";
import { writeLast } from "./lastPlace.js";

globalThis.IS_REACT_ACT_ENVIRONMENT = true;

const PROFILE_KEY = "hiring-radar.profile.v2";
const PROFILE = { role: "AI engineer", seniority: ["mid"], languages: ["English"], degree: "", degree_field: "", production: false, skills: ["python"] };
const COUNTS = { total: 1, all: 1, options: { seniorities: {}, german: {}, degree: {}, production: {}, window: {} } };
const JOB = {
  id: 42, title: "AI Engineer", company: "Acme", city: "Berlin", region: "eu",
  source: "greenhouse", sources: [{ source: "greenhouse", url: "https://example.com/jobs/42" }], url: "https://example.com/jobs/42", first_seen: "2026-12-01",
  extractor_version: 1, read: true, seniority: "mid", german: "required", degree: null,
  production: "required", required_skills: ["python"], nice_skills: [], description: "Python required.",
  skills: [{ skill_id: "python", display: "Python", requirement: "required", evidence: "Python" }],
  facts: { work_mode: "hybrid", years_min: 3, years_max: 5 },
};

let root, host, footer;
const reply = (url) => {
  const u = new URL(url, "http://x");
  if (u.pathname === "/api/stats") return { open_by_city: { Berlin: 50, Munich: 40 }, open_by_family_city: {}, last_updated: null };
  if (u.pathname === "/api/taxonomy") return { version: 1, skills: [{ id: "python", display: "Python", category: "language" }] };
  if (u.pathname === "/api/skills/related") return { skills: [] };
  if (u.pathname === "/api/skills") return { total: 1, skills: [{ skill_id: "python", display: "Python", count: 1 }], city_totals: { Berlin: 1, Munich: 1 } };
  if (u.pathname === "/api/jobs/counts") return COUNTS;
  if (u.pathname === "/api/jobs/places") return { total: 1, by_place: { Berlin: 1, Munich: 1 } };
  if (u.pathname === "/api/jobs") return { jobs: [{ ...JOB, id: 2 }, JOB], total: 2 };
  if (/^\/api\/jobs\/\d+$/.test(u.pathname)) return { ...JOB, id: Number(u.pathname.split("/").pop()) };
  if (u.pathname === "/api/auth/state") return { enabled: false };
  return { reason: "few_jobs", risers: [], fallers: [] };
};
const settle = () => act(async () => { await new Promise((r) => setTimeout(r, 80)); });
const mount = async (path) => {
  window.history.pushState(null, "", path);
  host = document.createElement("div");
  document.body.appendChild(host);
  footer = document.createElement("footer");
  footer.className = "for-agents";
  footer.innerHTML = '<p class="legal-links"><a href="/about-the-data">About the data</a></p>';
  document.body.appendChild(footer);
  root = createRoot(host);
  act(() => root.render(<App />));
  await settle();
};
const backLink = () => host.querySelector(".about-page a");

beforeEach(() => {
  localStorage.clear();
  sessionStorage.clear();
  vi.stubGlobal("fetch", async (url) => ({ ok: true, json: async () => reply(url) }));
  vi.spyOn(window, "scrollTo").mockImplementation(() => {});
});
afterEach(() => {
  act(() => root?.unmount());
  host?.remove();
  footer?.remove();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

describe('About the data "← Back" navigation (HIR-1161)', () => {
  it('returns to /jobs/42 after clicking "How the match works" on a job page, even with a remembered city', async () => {
    localStorage.setItem(PROFILE_KEY, JSON.stringify(PROFILE));
    writeLast("berlin", "ai-engineer");
    await mount("/jobs/42");
    const how = host.querySelector("a.how");
    expect(how).not.toBeNull();
    act(() => how.click());
    await settle();
    expect(window.location.pathname).toBe("/about-the-data");
    expect(backLink().getAttribute("href")).toBe("/jobs/42");
    act(() => backLink().click());
    await settle();
    expect(window.location.pathname).toBe("/jobs/42");
  });

  it('keeps /jobs/42 as the Back target if the footer "About the data" link is clicked again on /about-the-data', async () => {
    localStorage.setItem(PROFILE_KEY, JSON.stringify(PROFILE));
    await mount("/jobs/42");
    act(() => host.querySelector("a.how").click());
    await settle();
    expect(window.location.pathname).toBe("/about-the-data");
    act(() => footer.querySelector('a[href="/about-the-data"]').click());
    await settle();
    expect(backLink().getAttribute("href")).toBe("/jobs/42");
    act(() => backLink().click());
    await settle();
    expect(window.location.pathname).toBe("/jobs/42");
  });

  it.each([
    "/munich",
    "/compare/berlin+munich",
    "/munich/market",
    "/berlin/jobs/2",
    "/jobs/42",
  ])('returns to %s after clicking the footer "About the data" link', async (startPath) => {
    // Remember a different city in storage so a regression back to rememberedMarket() fails loudly.
    writeLast("frankfurt", null);
    await mount(startPath);
    const link = footer.querySelector('a[href="/about-the-data"]');
    act(() => link.click());
    await settle();
    expect(window.location.pathname).toBe("/about-the-data");
    expect(backLink().getAttribute("href")).toBe(startPath);
    act(() => backLink().click());
    await settle();
    expect(window.location.pathname).toBe(startPath);
  });

  it("uses a same-origin document.referrer when /about-the-data opens from a full page load", async () => {
    const refSpy = vi.spyOn(document, "referrer", "get").mockReturnValue(`${window.location.origin}/munich/market`);
    await mount("/about-the-data");
    expect(backLink().getAttribute("href")).toBe("/munich/market");
    act(() => backLink().click());
    await settle();
    expect(window.location.pathname).toBe("/munich/market");
    refSpy.mockRestore();
  });
});
