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
import { ABOUT_PATH, HOME, goAbout, parsePath, pathFor } from "./routes.js";
import { roleJobs } from "./format.js";

describe("the About the data page", () => {
  it("has its own address, and writes it back", () => {
    expect(ABOUT_PATH).toBe("/about-the-data");
    expect(parsePath("/about-the-data")).toEqual({ ...HOME, view: "about" });
    expect(pathFor(parsePath("/about-the-data"))).toBe("/about-the-data");
    expect(parsePath("/about-the-data/extra")).toEqual(HOME);
  });

  const html = renderToStaticMarkup(<AboutPage onBack={() => {}} />);

  it.each([
    "Where the jobs come from", "every day",
    "How a posting becomes a list of skills", "language model", "spot-check",
    "How the match works", "required skills you have, divided by the required skills the job lists",
    "Below 30% the job shows", "German, seniority, degree and production experience are not part of the number",
  ])("says %s", (words) => {
    expect(html).toContain(words);
  });

  it("speaks to people, not to agents or developers", () => {
    for (const word of ["MCP", "llms.txt", "taxonomy", "extractor", "API"]) expect(html).not.toContain(word);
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
