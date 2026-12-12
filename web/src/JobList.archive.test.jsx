// @vitest-environment jsdom
// HIR-740: a signed-in visitor archives a job from its row or from the opened job. It leaves
// the list and the count above it, Undo puts it back where it was, "Archived · N" lists the
// archived jobs and restores one, archiving a saved job takes it out of Saved, and signed
// out there is no archive control anywhere. Driven through a stand-in server, as a visitor
// clicks; the account's half (what reaches the server) is in account.test.js and
// tests/test_account_data.py.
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
// The account's answer to "which archived jobs do these filters cover": set per test.
let matching = [];

vi.mock("./api.js", async (orig) => {
  const real = await orig();
  return {
    ...real,
    api: {
      ...real.api,
      jobs: () => Promise.resolve({ jobs: JOBS, total: JOBS.length + 2 }),   // two more on a later page
      job: (id) => Promise.resolve(JOBS.find((j) => j.id === id)),
    },
  };
});
vi.mock("./accountSync.js", async (orig) => {
  const real = await orig();
  return { ...real, accountApi: { ...real.accountApi, archivedMatching: () => Promise.resolve({ job_ids: matching }) } };
});

const { default: JobList } = await import("./JobList.jsx");

globalThis.IS_REACT_ACT_ENVIRONMENT = true;

const FILTERS = { cities: ["Berlin"], compare: false, seniorities: [], families: [], requirement: "required", window: "open",
  german: "any", degree: "any", production: "any", skillIds: [], query: "", text: "" };

let host, root;
function Page({ signedIn }) {
  const [openId, setOpenId] = useState(null);
  const [filters, setFilters] = useState(FILTERS);
  return <JobList filters={filters} setFilters={setFilters} profile={null} taxonomy={{}} signedIn={signedIn}
    openId={openId} onOpen={setOpenId} onClose={() => setOpenId(null)} />;
}
const flush = () => act(async () => { await new Promise((r) => setTimeout(r, 0)); });
const land = async (signedIn = true) => { await act(async () => root.render(<Page signedIn={signedIn} />)); await flush(); };
const titles = () => [...host.querySelectorAll(".row .ti")].map((t) => t.textContent);
const count = () => host.querySelector("#jobs-title").textContent;
const paneTitle = () => host.querySelector(".pane #job-title")?.textContent ?? null;
const press = async (el) => { await act(async () => el.click()); await flush(); };
const rowButton = (title) => [...host.querySelectorAll(".row")].find((r) => r.textContent.includes(title)).querySelector(".row-archive");
const button = (text) => [...host.querySelectorAll("button")].find((b) => b.textContent.includes(text));
const paneButton = (text) => [...host.querySelectorAll(".pane button")].find((b) => b.textContent === text);

beforeEach(() => {
  localStorage.clear();
  matching = [];
  host = document.createElement("div"); document.body.appendChild(host); root = createRoot(host);
});
afterEach(() => { act(() => root.unmount()); host.remove(); });

describe("archiving a job, signed in", () => {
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

  it("from the opened job: it leaves the list and the next row opens", async () => {
    await land();
    expect(paneTitle()).toBe("Job A");
    await press(paneButton("Archive"));
    expect(titles()).toEqual(["Job B", "Job C"]);
    expect(paneTitle()).toBe("Job B");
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

describe("signed out", () => {
  it("has no archive control anywhere, and hides nothing", async () => {
    localStorage.setItem("hiring-radar.archived.v1", JSON.stringify([2]));
    await land(false);
    expect(titles()).toEqual(["Job A", "Job B", "Job C"]);
    expect(host.querySelector(".row-archive")).toBeNull();
    expect(paneButton("Archive")).toBeUndefined();
    expect(button("Archived")).toBeUndefined();
    expect(count()).toContain("5 open jobs");
  });
});
