// @vitest-environment jsdom
// HIR-605, HIR-627: the tabs, the skills line above the job list and the Skill demand tab (docs/city-page-ux-spec.md §0, §9).
// The last block drives the whole page with a stand-in server, so what it holds is what a
// visitor does: select bars, follow the button, change tabs, find the selection still there.
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { act } from "react";
import { createRoot } from "react-dom/client";
import { renderToStaticMarkup } from "react-dom/server";
import App from "./App.jsx";
import { CHART_LEAVES_OUT, FitLine, GapsPanel, SelectionBand, cityFit, marketHeading } from "./MarketTab.jsx";
import RelatedSkills from "./RelatedSkills.jsx";

globalThis.IS_REACT_ACT_ENVIRONMENT = true;

const ROWS = Array.from({ length: 20 }, (_, i) => ({ skill_id: `s${i + 1}`, display: `S${i + 1}`, count: 100 - i * 5, by_city: {} }));
const data = { total: 200, skills: ROWS };
const profile = { skills: ["s1", "s2", "s4", "s17"] };
const text = (el) => renderToStaticMarkup(el).replace(/<[^>]+>/g, " ").replace(/&#x27;/g, "'").replace(/\s+/g, " ").trim();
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

describe("the skills line above the job list", () => {
  const line = (props) => text(<FitLine place="Berlin" profile={profile} data={data} requirement="required" selected={[]}
    names={{ s1: "LLMs", s2: "RAG" }} onRemove={none} {...props} />);

  it("says how many of the place's top skills you have, and names the three most-asked you lack, without percentages", () => {
    expect(line()).toBe("You have 3 of Berlin's top 15 skills · missing S3 S5 S6");
    expect(line()).not.toContain("%");
  });

  it("shows the missing skills as pale tags, and no link to the Skill demand tab", () => {
    const html = renderToStaticMarkup(<FitLine place="Berlin" profile={profile} data={data} requirement="required" selected={[]} names={{}} onRemove={none} />);
    expect(html.match(/class="fit-tag"/g)).toHaveLength(3);
    expect(html).not.toContain("Explore");
  });

  // HIR-1163: the wider touch gap is for chips with a ✕ only.
  it("marks the line as holding removable chips only when skills are selected", () => {
    const plain = renderToStaticMarkup(<FitLine place="Berlin" profile={profile} data={data} requirement="required" selected={[]} names={{}} onRemove={none} />);
    expect(plain).toContain('class="fit-line"');
    const chips = renderToStaticMarkup(<FitLine place="Berlin" profile={profile} data={data} requirement="required" selected={["s1"]} names={{ s1: "LLMs" }} onRemove={none} />);
    expect(chips).toContain('class="fit-line has-x"');
  });

  it("names no gap when the profile has them all", () => {
    expect(line({ profile: { skills: ["s1", "s2"] }, data: { total: 10, skills: ROWS.slice(0, 2) } }))
      .toBe("You have 2 of Berlin's top 2 skills");
  });

  // HIR-710: no link to add a profile here; the opened job's match box is the one prompt.
  it("says nothing without a profile, and nothing while the numbers load", () => {
    for (const p of [{ profile: null }, { profile: { skills: [] } }]) expect(line(p)).toBe("");
    for (const p of [{ data: null }, { data: { total: 0, skills: [] } }]) expect(line(p)).toBe("");
  });

  it("shows the selected skills instead, and says listing when nice-to-have counts", () => {
    expect(line({ selected: ["s1", "s2"] })).toBe("Showing jobs requiring LLMs + RAG");
    expect(line({ selected: ["s1"], requirement: "all" })).toContain("Showing jobs listing LLMs");
  });
});

describe("the Market tab's own pieces", () => {
  it("heads the page with the count you have, or place and role alone without a profile (HIR-1312)", () => {
    const at = (p) => marketHeading({ place: "Berlin", role: "AI Engineer", profile: p, data });
    expect(at(profile)).toBe("Berlin · AI Engineer · you have 3 of the top 15 skills");
    expect(at(null)).toBe("Berlin · AI Engineer");
    expect(at({ skills: [] })).toBe("Berlin · AI Engineer");
  });

  it("lists five gaps, and no panel without a profile", () => {
    const html = renderToStaticMarkup(<GapsPanel profile={profile} data={data} onEditProfile={none} onSelect={none} />);
    expect(html.match(/<li/g)).toHaveLength(5);
    expect(html.match(/class="related-row"/g)).toHaveLength(5);
    expect(html).toContain("Have one of these? Add it to your profile ›");
    expect(renderToStaticMarkup(<GapsPanel profile={null} data={data} />)).toBe("");

    const picked = [];
    const box = document.createElement("div");
    const r = createRoot(box);
    act(() => r.render(<GapsPanel profile={profile} data={data} onEditProfile={none} onSelect={(id) => picked.push(id)} />));
    act(() => box.querySelector(".related-row").click());
    expect(picked).toEqual(["s3"]);
    act(() => r.unmount());
  });

  it("shows the band only with a selection, and no count before the answer is in", () => {
    const band = (props) => text(<SelectionBand selected={["s1"]} names={{ s1: "LLMs" }} requirement="required" onRemove={none} onShow={none} {...props} />);
    expect(band({ selected: [] })).toBe("");
    expect(band({ count: 41 })).toBe("Jobs requiring LLMs · 41 jobs Show 41 jobs →");
    expect(band({ count: 1 })).toBe("Jobs requiring LLMs · 1 job Show 1 job →");
    expect(band({ count: 0 })).toContain("Show 0 jobs →");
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
    if (u.pathname === "/api/stats") return { open_by_city: { Berlin: 50, Munich: 40 }, open_by_family_city: { "ai-engineer": { Berlin: 50, Munich: 40 } }, last_updated: null };
    if (u.pathname === "/api/taxonomy") return { version: 1, skills: ROWS.map((s) => ({ id: s.skill_id, display: s.display, aliases: [] })) };
    if (u.pathname === "/api/skills") return { ...data, city_totals: { Berlin: 50, Munich: 40 } };
    if (u.pathname === "/api/skills/related") return { selected_count: 41, total: 200, skills: [{ skill_id: "s9", display: "S9", pct: 50, base_pct: 30 }] };
    if (u.pathname === "/api/jobs/counts") { const n = u.searchParams.getAll("skill").length ? 4 : 30; return { total: n, all: n, options: {} }; }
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
    // HIR-833: the band's number is the job list's ("Show 4 jobs" opens 4), as the query row's.
    expect(host.querySelector(".sel-band").textContent).toContain("· 4 jobs");
    expect(host.querySelector(".qb-right .qcount").textContent).toMatch(/^4 jobs/);
    expect(host.textContent).not.toContain("An example");
    await click(host.querySelector(".related-row"));
    expect(host.querySelectorAll(".sel-band .chip-filter")).toHaveLength(3);
    expect(asked.some((a) => a.startsWith("/api/skills/related") && a.includes("skill=s1&skill=s2&skill=s9"))).toBe(true);
  });

  it("opens Jobs with the selection applied, and keeps it through every tab", async () => {
    await click(host.querySelectorAll(".bar-row")[0]);
    await click(host.querySelector(".sel-go"));
    expect(window.location.pathname).toBe("/berlin/ai-engineer");
    expect(host.querySelector(".fit-line").textContent).toContain("Showing jobs requiring S1");
    expect(asked.some((a) => a.startsWith("/api/jobs?") && a.includes("skill=s1"))).toBe(true);
    await click(tab("Compare cities"));
    expect(window.location.pathname).toBe("/compare/berlin+munich");
    expect(tab("Compare cities").getAttribute("aria-current")).toBe("page");
    await click(tab("Skill demand"));
    expect(window.location.pathname).toBe("/berlin/ai-engineer/market");
    expect(host.querySelectorAll(".sel-band .chip-filter")).toHaveLength(1);
  });

  // HIR-627: two rows between the filters and the first job — the tabs with search and
  // Saved, then the count with the sort and the skills line. No banner, no strip.
  it("puts search and Saved in the tab row on Jobs, and the count, sort and skills line in one row under it", async () => {
    await click(tab("Jobs"));
    const tools = host.querySelector(".tabs .tabs-tools");
    expect(tools.querySelector("#q")).not.toBeNull();
    expect(tools.querySelector(".saved-toggle")).not.toBeNull();
    const head = host.querySelector(".jobs-head.city");
    expect(head.querySelector(".l").textContent).toBe("0 jobsSortNewestOldestMost repostedCompany A–Z");
    expect(head.querySelector("label[for=sort]").className).toBe("sr");
    // HIR-710: no profile, so no skills line and no "Add a profile to see how you match"
    expect(head.querySelector(".r .fit-line")).toBeNull();
    expect(head.textContent).not.toContain("Add a profile to see how you match");
    expect(head.querySelector(".r .chip-add")).not.toBeNull();
    expect(host.querySelectorAll(".jobs-head")).toHaveLength(1);
    expect(host.querySelector(".card.jobs #q")).toBeNull();
    for (const gone of ["Explore the market", "Connect your AI assistant"]) expect(host.textContent).not.toContain(gone);
  });

  it("names the second tab Skill demand, on the tab and in the browser's title, and leaves the tab row bare there", async () => {
    expect(tab("Skill demand").getAttribute("aria-current")).toBe("page");
    expect(tab("Market")).toBeUndefined();
    expect(document.title).toBe("Skill demand · Berlin · Hiring Radar");
    expect(host.querySelector(".tabs-tools")).toBeNull();
    expect(host.querySelector(".jobs-head")).toBeNull();
  });

  // HIR-614 / HIR-1294: the chart's count is lower than the job list's, explained in an
  // accessible info tooltip beside the chart note on Skill demand only.
  it("says under the chart why the Jobs tab can list more, on Skill demand only", async () => {
    const tip = host.querySelector(".chart-note .info-tip");
    expect(tip).not.toBeNull();
    expect(tip.getAttribute("aria-label")).toBe(CHART_LEAVES_OUT);
    expect(tip.getAttribute("aria-label")).toContain("postings not yet read");
    await click(tab("Compare cities"));
    expect(host.querySelector(".chart-note .info-tip")).toBeNull();
    await click(tab("Jobs"));
    expect(host.querySelector(".chart-note .info-tip")).toBeNull();
  });

  it("comes back from Compare to All of Germany, not to its first city", async () => {
    act(() => { window.history.pushState(null, "", "/all-germany"); window.dispatchEvent(new PopStateEvent("popstate")); });
    await settle();
    await click(tab("Compare cities"));
    await click(tab("Jobs"));
    expect(window.location.pathname).toBe("/all-germany");
  });
});
