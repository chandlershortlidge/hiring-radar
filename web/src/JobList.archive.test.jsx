// @vitest-environment jsdom
// HIR-740, HIR-788: a visitor, signed in or not, archives a job from its row or from the
// opened job. It leaves the list and the count above it, Undo puts it back where it was,
// the opened job's button turns into "Archived" and brings the job back when tapped again,
// "Archived · N" lists the archived jobs and restores one, and archiving a saved job takes
// it out of Saved. The list hides no job as closed (HIR-788). Driven through a stand-in
// server, as a visitor clicks; the account's half (what reaches the server) is in
// account.test.js and tests/test_account_data.py.
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { act, useState } from "react";
import { createRoot } from "react-dom/client";

const JOBS = [
  { id: 3, title: "Job A" }, { id: 2, title: "Job B" }, { id: 1, title: "Job C" },
].map((j) => ({
  company: "Co", first_seen: "2026-12-01T00:00:00+00:00", last_seen: "2026-12-09T00:00:00+00:00", sources: [],
  required_skills: [], nice_skills: [], skills: [], skill_counts: {}, description_text: "", places: ["Berlin"], status: "open", repost_count: 0,
  german: null, production: null, degree: null, degree_requirement: null, degree_or_equivalent: false, seniority: null, ...j,
}));
// The server's answer to "which archived jobs do these filters cover": set per test.
let matching = [];
// Its per-city half, and the list's city split, for compare mode (HIR-766).
let matchingByCity = {};
let citySplit;
// What the list asked the server for, newest last.
let asked = [];
// The ids each one-request load of the Saved or Archived view sent, and how many single
// jobs were asked for in full (HIR-869).
let byIds = [];
let details = 0;

vi.mock("./api.js", async (orig) => {
  const real = await orig();
  return {
    ...real,
    api: {
      ...real.api,
      jobs: (f) => { asked.push(f); return Promise.resolve({ jobs: JOBS, total: JOBS.length + 2, city_split: citySplit }); },   // two more on a later page
      job: (id) => { details += 1; return Promise.resolve(JOBS.find((j) => j.id === id)); },
      jobsByIds: (ids) => { byIds.push(ids); return Promise.resolve({ jobs: JOBS.filter((j) => ids.includes(j.id)) }); },
      jobsMatching: () => Promise.resolve({ job_ids: matching, by_city: matchingByCity }),
    },
  };
});

const { default: JobList } = await import("./JobList.jsx");

globalThis.IS_REACT_ACT_ENVIRONMENT = true;

const FILTERS = { cities: ["Berlin"], compare: false, seniorities: [], families: [], requirement: "required", window: "open",
  german: "any", degree: "any", production: "any", skillIds: [], query: "", text: "" };

let host, root;
function Page({ start = FILTERS }) {
  const [openId, setOpenId] = useState(null);
  const [filters, setFilters] = useState(start);
  return <JobList filters={filters} setFilters={setFilters} profile={null} taxonomy={{}}
    openId={openId} onOpen={setOpenId} onClose={() => setOpenId(null)} />;
}
const flush = () => act(async () => { await new Promise((r) => setTimeout(r, 0)); });
const land = async (start) => { await act(async () => root.render(<Page start={start} />)); await flush(); };
const titles = () => [...host.querySelectorAll(".row .ti")].map((t) => t.textContent);
const count = () => host.querySelector("#jobs-title").textContent;
const paneTitle = () => host.querySelector(".pane #job-title")?.textContent ?? null;
const press = async (el) => { await act(async () => el.click()); await flush(); };
const rowButton = (title) => [...host.querySelectorAll(".row")].find((r) => r.textContent.includes(title)).querySelector(".row-archive");
const button = (text) => [...host.querySelectorAll("button")].find((b) => b.textContent.includes(text));
// The pane's buttons by the word showing: Save / Archive lay both words in one box (HIR-783).
const shown = (b) => [...b.querySelectorAll(".save-word > span:not(.off)")].map((x) => x.textContent).join("") || b.textContent;
const paneButton = (text) => [...host.querySelectorAll(".pane button")].find((b) => shown(b) === text);

beforeEach(() => {
  localStorage.clear();
  matching = [];
  matchingByCity = {};
  citySplit = undefined;
  asked = [];
  byIds = [];
  details = 0;
  host = document.createElement("div"); document.body.appendChild(host); root = createRoot(host);
});
afterEach(() => { act(() => root.unmount()); host.remove(); });

describe("archiving a job", () => {
  it("from its row: the job leaves the list and the count drops by one", async () => {
    await land();
    expect(titles()).toEqual(["Job A", "Job B", "Job C"]);
    expect(count()).toContain("5 open jobs");
    await press(rowButton("Job B"));
    expect(titles()).toEqual(["Job A", "Job C"]);
    expect(count()).toContain("4 open jobs");
    expect(JSON.parse(localStorage.getItem("hiring-radar.archived.v1"))).toEqual([2]);
  });

  it("Undo brings it back in the same position", async () => {
    await land();
    await press(rowButton("Job B"));
    expect(host.querySelector(".undo-bar").textContent).toContain("Archived Co — Job B.");
    await press(button("Undo"));
    expect(titles()).toEqual(["Job A", "Job B", "Job C"]);
    expect(count()).toContain("5 open jobs");
    expect(host.querySelector(".undo-bar")).toBeNull();
  });

  it("from the opened job: it leaves the list, stays open, and its button reads Archived", async () => {
    await land();
    expect(paneTitle()).toBe("Job A");
    await press(paneButton("Archive"));
    expect(titles()).toEqual(["Job B", "Job C"]);
    expect(count()).toContain("4 open jobs");
    expect(paneTitle()).toBe("Job A");
    expect(paneButton("Archived").getAttribute("aria-pressed")).toBe("true");
    expect(button("Archived · 1")).toBeTruthy();
  });

  it("tapping Archived in the opened job brings it back, with its save", async () => {
    localStorage.setItem("hiring-radar.saved.v1", JSON.stringify([3]));
    await land();
    await press(paneButton("Archive"));
    expect(button("Saved · 0")).toBeTruthy();
    await press(paneButton("Archived"));
    expect(titles()).toEqual(["Job A", "Job B", "Job C"]);
    expect(paneTitle()).toBe("Job A");
    expect(paneButton("Archive")).toBeTruthy();
    expect(button("Saved · 1")).toBeTruthy();
    expect(JSON.parse(localStorage.getItem("hiring-radar.archived.v1"))).toEqual([]);
  });

  it("opening another job lets the archived one go", async () => {
    await land();
    await press(paneButton("Archive"));
    await press([...host.querySelectorAll(".row")].find((r) => r.textContent.includes("Job C")));
    expect(paneTitle()).toBe("Job C");
    expect(titles()).toEqual(["Job B", "Job C"]);
  });

  it("Save and Archive keep one width whichever word shows (both words share one box)", async () => {
    await land();
    for (const words of [["Save", "Saved"], ["Archive", "Archived"]]) {
      const b = paneButton(words[0]);
      expect([...b.querySelectorAll(".save-word > span")].map((x) => x.textContent)).toEqual(words);
    }
  });

  it("stays gone after a reload: the list reads the archive kept for the account", async () => {
    localStorage.setItem("hiring-radar.archived.v1", JSON.stringify([1]));
    await land();
    expect(titles()).toEqual(["Job A", "Job B"]);
    expect(count()).toContain("4 open jobs");
  });

  it("the count also leaves out an archived job on a page not loaded yet", async () => {
    localStorage.setItem("hiring-radar.archived.v1", JSON.stringify([77]));
    matching = [77];
    await land();
    expect(titles()).toEqual(["Job A", "Job B", "Job C"]);
    expect(count()).toContain("4 open jobs");
  });

  it("an archived job somewhere else is not taken off this list's count", async () => {
    localStorage.setItem("hiring-radar.archived.v1", JSON.stringify([88]));
    await land();
    expect(count()).toContain("5 open jobs");
  });

  it("Archived · N lists the archived jobs and restores one", async () => {
    await land();
    await press(rowButton("Job C"));
    await press(rowButton("Job A"));
    await press(button("Archived · 2"));
    expect(count()).toBe("Archived jobs");
    expect(titles().sort()).toEqual(["Job A", "Job C"]);
    await press(rowButton("Job C"));   // the row's button reads Restore here
    expect(titles()).toEqual(["Job A"]);
    expect(button("Archived · 1")).toBeTruthy();
    await press(button("Archived · 1"));   // back to the list
    expect(titles()).toEqual(["Job B", "Job C"]);
  });

  it("archiving a saved job takes it out of Saved; Undo saves it again", async () => {
    localStorage.setItem("hiring-radar.saved.v1", JSON.stringify([2]));
    await land();
    expect(button("Saved · 1")).toBeTruthy();
    await press(rowButton("Job B"));
    expect(button("Saved · 0")).toBeTruthy();
    expect(JSON.parse(localStorage.getItem("hiring-radar.saved.v1"))).toEqual([]);
    await press(button("Undo"));
    expect(button("Saved · 1")).toBeTruthy();
    expect(JSON.parse(localStorage.getItem("hiring-radar.archived.v1"))).toEqual([]);
  });
});

describe("the Archived view's requests (HIR-869)", () => {
  it("opening it asks once for every archived job, and restoring one asks for nothing more", async () => {
    localStorage.setItem("hiring-radar.archived.v1", JSON.stringify([3, 2, 1]));
    await land();
    const before = details;
    await press(button("Archived · 3"));
    expect(titles().sort()).toEqual(["Job A", "Job B", "Job C"]);
    expect(byIds).toEqual([[3, 2, 1]]);
    // At most the opened job's own full request; never one per archived job.
    expect(details - before).toBeLessThanOrEqual(1);
    const opened = details;
    await press(rowButton("Job B"));   // Restore
    await press(rowButton("Job C"));
    expect(titles()).toEqual(["Job A"]);
    expect(byIds).toHaveLength(1);
    expect(details - opened).toBeLessThanOrEqual(2);   // the pane moving to the next job
  });

  it("a job archived again from another tab is asked for alone", async () => {
    localStorage.setItem("hiring-radar.archived.v1", JSON.stringify([3, 2]));
    await land();
    await press(button("Archived · 2"));
    localStorage.setItem("hiring-radar.archived.v1", JSON.stringify([3, 2, 1]));
    await act(async () => window.dispatchEvent(new StorageEvent("storage", { key: "hiring-radar.archived.v1" })));
    await flush();
    expect(byIds).toEqual([[3, 2], [1]]);
    expect(titles().sort()).toEqual(["Job A", "Job B", "Job C"]);
  });

  it("opening the view again asks afresh", async () => {
    localStorage.setItem("hiring-radar.archived.v1", JSON.stringify([3]));
    await land();
    await press(button("Archived · 1"));
    await press(button("Archived · 1"));   // back to the list
    await press(button("Archived · 1"));
    expect(byIds).toEqual([[3], [3]]);
    expect(titles()).toEqual(["Job A"]);
  });
});

describe("the list hides no job as closed (HIR-788)", () => {
  it("asks the server for every job at Currently open, and says jobs, not open jobs", async () => {
    await land();
    expect(asked.at(-1).window).toBe("open");
    expect(count()).toContain("5 open jobs");
  });

  it("lists a closed job with no Closed mark; the Archived view still names it", async () => {
    const closed = JOBS[1];
    closed.status = "closed";
    try {
      await land();
      expect(titles()).toEqual(["Job A", "Job B", "Job C"]);
      const row = () => [...host.querySelectorAll(".row")].find((r) => r.textContent.includes("Job B"));
      expect(row().textContent).not.toContain("Closed");
      await press(rowButton("Job B"));
      await press(button("Archived · 1"));
      expect(row().textContent).toContain("Closed");
    } finally { closed.status = "open"; }
  });
});

describe("compare mode: each city's number leaves out archived jobs (HIR-766)", () => {
  const COMPARE = { ...FILTERS, cities: ["Berlin", "Munich"], compare: true };
  // Five jobs: four in Berlin, two in Munich, one of them in both. Job A is in Berlin only.
  beforeEach(() => { citySplit = { by_city: { Berlin: 4, Munich: 2 }, in_several: 1 }; });

  it("archiving a Berlin job takes one off the count and off Berlin, not off Munich", async () => {
    await land(COMPARE);
    expect(count()).toContain("5 open jobs (1 listed in both cities)");
    expect(count()).toContain("Berlin 4 + Munich 2");
    await press(rowButton("Job A"));
    expect(count()).toContain("4 open jobs (1 listed in both cities)");
    expect(count()).toContain("Berlin 3 + Munich 2");
  });

  it("a job archived earlier, not on this page, comes off the city the server names", async () => {
    localStorage.setItem("hiring-radar.archived.v1", JSON.stringify([77]));
    matching = [77];
    matchingByCity = { Munich: [77] };
    await land(COMPARE);
    expect(count()).toContain("4 open jobs (1 listed in both cities)");
    expect(count()).toContain("Berlin 4 + Munich 1");
  });

  it("an archived job in both cities comes off each city and off the both-cities note", async () => {
    localStorage.setItem("hiring-radar.archived.v1", JSON.stringify([77]));
    matching = [77];
    matchingByCity = { Berlin: [77], Munich: [77] };
    await land(COMPARE);
    expect(count()).toContain("4 open jobs ·");
    expect(count()).not.toContain("listed in both");
    expect(count()).toContain("Berlin 3 + Munich 1");
  });
});
