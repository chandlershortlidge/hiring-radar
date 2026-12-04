// @vitest-environment jsdom
// HIR-605: the tabs, the Jobs tab's strip and the Market tab (docs/city-page-ux-spec.md §0, §9).
// The last block drives the whole page with a stand-in server, so what it holds is what a
// visitor does: select bars, follow the button, change tabs, find the selection still there.
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { act } from "react";
import { createRoot } from "react-dom/client";
import { renderToStaticMarkup } from "react-dom/server";
import App from "./App.jsx";
import { GapsPanel, SelectionBand, Strip, cityFit, marketHeading } from "./MarketTab.jsx";
import RelatedSkills from "./RelatedSkills.jsx";

globalThis.IS_REACT_ACT_ENVIRONMENT = true;

const ROWS = Array.from({ length: 20 }, (_, i) => ({ skill_id: `s${i + 1}`, display: `S${i + 1}`, count: 100 - i * 5, by_city: {} }));
const data = { total: 200, skills: ROWS };
const profile = { skills: ["s1", "s2", "s4", "s17"] };
const text = (el) => renderToStaticMarkup(el).replace(/<[^>]+>/g, " ").replace(/\s+/g, " ").trim();
const none = () => {};

describe("the profile against a market", () => {
  it("counts the 15 most-asked skills, not the whole chart", () => {
    const f = cityFit(profile, ROWS, 200);
    expect([f.have, f.of]).toEqual([3, 15]); // s17 is in the profile but outside the top 15
  });

  it("says how many skills there are when the market has fewer than 15", () => {
    expect(cityFit(profile, ROWS.slice(0, 4), 200)).toMatchObject({ have: 3, of: 4 });
  });

  it("ranks the gaps by demand, with share and job count", () => {
    expect(cityFit(profile, ROWS, 200).gaps[0]).toEqual({ id: "s3", name: "S3", count: 90, pct: 45 });
  });
});

describe("the strip on Jobs", () => {
  const strip = (props) => text(<Strip place="Berlin" profile={profile} data={data} requirement="required" selected={[]}
    names={{ s1: "LLMs", s2: "RAG" }} onRemove={none} onExplore={none} href="/berlin/market" {...props} />);

  it("says how many top skills you have and the two most-asked you lack", () => {
    expect(strip()).toBe("You have 3 of the top 15 skills in Berlin. Most-asked you lack: S3 (45%), S5 (40%) · Explore the market →");
  });

  it("names no gap when the profile has them all", () => {
    expect(strip({ profile: { skills: ["s1", "s2"] }, data: { total: 10, skills: ROWS.slice(0, 2) } }))
      .toBe("You have 2 of the top 2 skills in Berlin. · Explore the market →");
  });

  it("makes no claim about the visitor without profile skills or numbers", () => {
    for (const p of [{ profile: null }, { profile: { skills: [] } }, { data: null }, { data: { total: 0, skills: [] } }]) {
      expect(strip(p)).not.toContain("You have");
    }
  });

  it("shows the selected skills instead, and says listing when nice-to-have counts", () => {
    expect(strip({ selected: ["s1", "s2"] })).toBe("Showing jobs requiring LLMs + RAG Explore the market →");
    expect(strip({ selected: ["s1"], requirement: "all" })).toContain("Showing jobs listing LLMs");
  });
});

describe("the Market tab's own pieces", () => {
  it("heads the page with the count you have, or the job count without a profile", () => {
    const at = (p) => marketHeading({ place: "Berlin", role: "AI Engineer", profile: p, data });
    expect(at(profile)).toBe("Berlin · AI Engineer · you have 3 of the top 15 skills");
    expect(at(null)).toBe("Berlin · AI Engineer · 200 jobs");
    expect(at({ skills: [] })).toBe("Berlin · AI Engineer · 200 jobs");
  });

  it("lists five gaps, and no panel without a profile", () => {
    const html = renderToStaticMarkup(<GapsPanel profile={profile} data={data} onEditProfile={none} />);
    expect(html.match(/<li/g)).toHaveLength(5);
    expect(html).toContain("Have one of these? Add it to your profile ›");
    expect(renderToStaticMarkup(<GapsPanel profile={null} data={data} />)).toBe("");
  });

  it("shows the band only with a selection, and no count before the answer is in", () => {
    const band = (props) => text(<SelectionBand selected={["s1"]} names={{ s1: "LLMs" }} requirement="required" onRemove={none} onShow={none} {...props} />);
    expect(band({ selected: [] })).toBe("");
    expect(band({ count: 41, total: 158 })).toBe("Jobs requiring LLMs · 41 of 158 Show 41 jobs →");
    expect(band({ count: 0, total: 158 })).toContain("Show 0 jobs →");
    expect(band()).toBe("Jobs requiring LLMs Show jobs →");
  });

  it("keeps the related panel in place while loading or failed, on Market only", () => {
    const rel = (props) => text(<RelatedSkills filters={{ skillIds: ["s1"] }} skillNames={["LLMs"]} data={null} onAdd={none} {...props} />);
    expect(rel()).toBe("");
    expect(rel({ market: true })).toContain("Loading");
    expect(rel({ market: true, failed: true })).toContain("could not be loaded");
  });
});

describe("the tabs, driven as a visitor would", () => {
  let root;
  let host;
  let asked;
  const reply = (url) => {
    const u = new URL(url, "http://x");
    asked.push(u.pathname + u.search);
    if (u.pathname === "/api/stats") return { open_by_city: { Berlin: 50, Munich: 40 }, last_updated: null };
    if (u.pathname === "/api/taxonomy") return { version: 1, skills: ROWS.map((s) => ({ id: s.skill_id, display: s.display, aliases: [] })) };
    if (u.pathname === "/api/skills") return { ...data, city_totals: { Berlin: 50, Munich: 40 } };
    if (u.pathname === "/api/skills/related") return { selected_count: 41, total: 200, skills: [{ skill_id: "s9", display: "S9", pct: 50, base_pct: 30 }] };
    if (u.pathname === "/api/jobs") return { jobs: [], total: 0 };
    return { reason: "few_jobs", risers: [], fallers: [] };
  };
  const settle = () => act(async () => { await new Promise((r) => setTimeout(r, 300)); });
  const tab = (name) => [...host.querySelectorAll(".tabs a")].find((a) => a.textContent === name);
  const click = async (el) => { act(() => el.click()); await settle(); };

  beforeEach(async () => {
    asked = [];
    vi.stubGlobal("fetch", async (url) => ({ ok: true, json: async () => reply(url) }));
    vi.spyOn(window, "scrollTo").mockImplementation(none);
    window.history.pushState(null, "", "/berlin/ai-engineer/market");
    host = document.createElement("div");
    document.body.appendChild(host);
    root = createRoot(host);
    act(() => root.render(<App />));
    await settle();
  });
  afterEach(() => { act(() => root.unmount()); host.remove(); vi.unstubAllGlobals(); vi.restoreAllMocks(); });

  it("shows the top skill as an example with nothing selected, and says so", () => {
    expect(host.textContent).toContain("Jobs requiring S1 also require");
    expect(host.textContent).toContain("An example, using the top skill.");
    expect(host.querySelector(".sel-band")).toBeNull();
  });

  it("selects several bars with plain clicks, and a related row adds one more", async () => {
    const bars = () => host.querySelectorAll(".bar-row");
    await click(bars()[0]);
    await click(bars()[1]);
    expect(host.querySelector(".sel-band").textContent).toContain("41 of 200");
    expect(host.textContent).not.toContain("An example");
    await click(host.querySelector(".related-row"));
    expect(host.querySelectorAll(".sel-band .chip-filter")).toHaveLength(3);
    expect(asked.some((a) => a.startsWith("/api/skills/related") && a.includes("skill=s1&skill=s2&skill=s9"))).toBe(true);
  });

  it("opens Jobs with the selection applied, and keeps it through every tab", async () => {
    await click(host.querySelectorAll(".bar-row")[0]);
    await click(host.querySelector(".sel-go"));
    expect(window.location.pathname).toBe("/berlin/ai-engineer");
    expect(host.querySelector(".strip").textContent).toContain("Showing jobs requiring S1");
    expect(asked.some((a) => a.startsWith("/api/jobs?") && a.includes("skill=s1"))).toBe(true);
    await click(tab("Compare cities"));
    expect(window.location.pathname).toBe("/compare/berlin+munich");
    expect(tab("Compare cities").getAttribute("aria-current")).toBe("page");
    await click(tab("Market"));
    expect(window.location.pathname).toBe("/berlin/ai-engineer/market");
    expect(host.querySelectorAll(".sel-band .chip-filter")).toHaveLength(1);
  });

  it("comes back from Compare to All of Germany, not to its first city", async () => {
    act(() => { window.history.pushState(null, "", "/all-germany"); window.dispatchEvent(new PopStateEvent("popstate")); });
    await settle();
    await click(tab("Compare cities"));
    await click(tab("Jobs"));
    expect(window.location.pathname).toBe("/all-germany");
  });
});
