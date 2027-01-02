// HIR-665: copy that undermined trust, found by the persona walk-throughs of 6 Dec.
// - There was no page for people saying where the jobs come from, how a posting becomes
//   skills and what the match percentage is: only /llms.txt, written for AI agents. Now
//   /about-the-data, linked from the footer on every page and from the opened job's match box.
// - The chart's tooltip said "25% of 153 open AI-engineering jobs" with All jobs picked.
import { afterEach, describe, expect, it, vi } from "vitest";
import { readFileSync } from "node:fs";
import { renderToStaticMarkup } from "react-dom/server";
import { AboutPage } from "./AboutData.jsx";
import { MatchBox } from "./JobList.jsx";
import { ABOUT_PATH, HOME, goAbout, parsePath, pathFor, referrerRoute } from "./routes.js";
import { roleJobs } from "./format.js";

describe("the About the data page", () => {
  it("has its own address, and writes it back", () => {
    expect(ABOUT_PATH).toBe("/about-the-data");
    expect(parsePath("/about-the-data")).toEqual({ ...HOME, view: "about" });
    expect(pathFor(parsePath("/about-the-data"))).toBe("/about-the-data");
    expect(parsePath("/about-the-data/extra")).toEqual(HOME);
  });

  const html = renderToStaticMarkup(<AboutPage onBack={() => {}} backHref="/jobs/42" />);

  it.each([
    "Where the jobs come from", "every day",
    "company job boards (such as Greenhouse, Ashby, and Lever) and from public job feeds",
    "Apply links to that source&#x27;s listing",
    "shows the destination site under the Apply button before you click",
    "How a posting becomes a list of skills", "language model", "spot-check",
    "How the match works", "required skills you have, divided by the required skills the job lists",
    "Below 30% the job shows", "German, seniority, degree and production experience are not part of the number",
    "each job shows its seniority and degree on its own (and German in European cities, or salary in US ones)",
    "filter the job list by any of them",
  ])("says %s", (words) => {
    expect(html).toContain(words);
  });

  it("does not claim each job shows production experience on its own (HIR-1161)", () => {
    expect(html).not.toContain("the job shows each of them on its own");
  });

  it("sets the Back link href to the page it returns to (HIR-1161)", () => {
    expect(html).toContain('href="/jobs/42"');
  });

  it("speaks to people, not to agents or developers", () => {
    for (const word of ["MCP", "llms.txt", "taxonomy", "extractor", "API"]) expect(html).not.toContain(word);
  });

  it("links to the public GitHub repository for the skill list, instructions, and accuracy checks (HIR-1318)", () => {
    expect(html).toContain('href="https://github.com/chandlershortlidge/hiring-radar"');
    expect(html).toContain('target="_blank"');
    expect(html).toContain('rel="noopener noreferrer"');
  });

  it("states the CC BY 4.0 license for aggregated skill-demand statistics only (HIR-1370)", () => {
    expect(html).toContain('href="https://creativecommons.org/licenses/by/4.0/"');
    expect(html).toContain("CC BY 4.0");
    expect(html).toContain("original job postings remain the property of their employers");
  });
});

describe("the links to it", () => {
  afterEach(() => vi.unstubAllGlobals());

  it("go there without reloading the page: the address changes and the app is told", () => {
    const pushState = vi.fn(), dispatchEvent = vi.fn(), scrollTo = vi.fn();
    vi.stubGlobal("window", { history: { pushState }, dispatchEvent, scrollTo });
    vi.stubGlobal("PopStateEvent", class { constructor(type) { this.type = type; } });
    const e = { preventDefault: vi.fn(), button: 0 };
    goAbout(e);
    expect(e.preventDefault).toHaveBeenCalled();
    expect(pushState).toHaveBeenCalledWith(null, "", "/about-the-data");
    expect(dispatchEvent.mock.calls[0][0].type).toBe("popstate");
  });

  it("do not push a duplicate history entry when already on /about-the-data (HIR-1161)", () => {
    const pushState = vi.fn(), dispatchEvent = vi.fn(), scrollTo = vi.fn();
    vi.stubGlobal("window", { location: { pathname: "/about-the-data" }, history: { pushState }, dispatchEvent, scrollTo });
    const e = { preventDefault: vi.fn(), button: 0 };
    goAbout(e);
    expect(e.preventDefault).toHaveBeenCalled();
    expect(pushState).not.toHaveBeenCalled();
    expect(dispatchEvent).not.toHaveBeenCalled();
    expect(scrollTo).toHaveBeenCalledWith(0, 0);
  });

  it("leave a ctrl- or cmd-click to the browser, so it opens in a new tab", () => {
    const pushState = vi.fn();
    vi.stubGlobal("window", { history: { pushState }, dispatchEvent: vi.fn(), scrollTo: vi.fn() });
    const e = { preventDefault: vi.fn(), metaKey: true, button: 0 };
    goAbout(e);
    expect(e.preventDefault).not.toHaveBeenCalled();
    expect(pushState).not.toHaveBeenCalled();
  });

  it("sit in the footer on every page, beside the legal links", () => {
    const html = readFileSync(new URL("../index.html", import.meta.url), "utf8");
    expect(html).toContain('<a href="/about-the-data">About the data</a> · <a href="/impressum">Impressum</a>');
  });

  it("parse a same-origin referrer back to its route, ignoring /about-the-data, server pages, and external sites (HIR-1161)", () => {
    const origin = "https://hiringradar.app";
    expect(referrerRoute(`${origin}/jobs/42`, origin)).toEqual({ ...HOME, view: "job", jobId: 42 });
    expect(referrerRoute(`${origin}/munich`, origin)).toEqual({ ...HOME, view: "city", place: "munich", family: null });
    expect(referrerRoute(`${origin}/munich/market`, origin)).toEqual({ ...HOME, view: "city", place: "munich", family: null, tab: "market" });
    expect(referrerRoute(`${origin}/compare/berlin+munich`, origin)).toEqual({ ...HOME, view: "compare", cities: ["Berlin", "Munich"], family: null });
    expect(referrerRoute(`${origin}/berlin/jobs/2`, origin)).toEqual({ ...HOME, view: "city", place: "berlin", family: null, jobId: 2 });
    expect(referrerRoute(`${origin}/`, origin)).toEqual(HOME);
    expect(referrerRoute(`${origin}/about-the-data`, origin)).toBeNull();
    expect(referrerRoute(`${origin}/impressum`, origin)).toBeNull();
    expect(referrerRoute("https://example.com/munich", origin)).toBeNull();
    expect(referrerRoute("", origin)).toBeNull();
  });

  const job = { id: 1, extractor_version: 1 };
  const box = (cov, j = job) => renderToStaticMarkup(<MatchBox cov={cov} job={j} />);

  it("sit under a profile's match, a number or Low", () => {
    expect(box({ covered: 2, total: 3 })).toContain('href="/about-the-data"');
    expect(box({ covered: 2, total: 3 })).toContain("How the match works");
    expect(box({ covered: 0, total: 3 })).toContain("How the match works");
    expect(box({ covered: 0, total: 0 })).toContain("How the match works");
  });

  it("do not sit under a posting not read yet, where there is nothing to explain", () => {
    expect(box({ covered: 0, total: 0 }, { id: 1, read: false })).not.toContain("How the match works");
  });
});

describe("the chart's tooltip with every role picked", () => {
  it("says jobs, not AI-engineering jobs", () => {
    expect(roleJobs(null)).toBe("jobs");
    expect(`open ${roleJobs(null)}`).toBe("open jobs");
  });

  it("still names a picked family", () => {
    expect(roleJobs("ai-engineer")).toBe("AI Engineer jobs");
  });

  it("is what the page passes to the chart", () => {
    const app = readFileSync(new URL("./App.jsx", import.meta.url), "utf8");
    expect(app).toContain("const roleLabel = roleJobs(market.family);");
    expect(app).not.toContain("AI-engineering jobs");
  });
});

// The jobs strip once read "missing LLMs APIs Agents Junior". The strip names only skills
// from the skill list, and the list holds no seniority word (git history: it never held
// "Junior"), so this keeps it that way: a level added as a skill would show up there.
describe("the line above the job list names skills, never a level", () => {
  const list = JSON.parse(readFileSync(new URL("../../taxonomy/skills.json", import.meta.url), "utf8"));
  const LEVELS = /^(junior|mid|mid-level|senior|lead|principal|staff|intern|entry[- ]level|graduate)$/i;

  it("because no skill in the list is a seniority word", () => {
    const levels = list.skills.flatMap((s) => [s.id, s.display, ...(s.aliases || [])]).filter((w) => LEVELS.test(w));
    expect(levels).toEqual([]);
  });
});
