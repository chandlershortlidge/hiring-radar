// @vitest-environment jsdom
// HIR-870: when the job list fails to load, the heading must not claim "0 jobs" above
// "Couldn't load the jobs" — that reads as a fact about the city, not an error. After a
// successful "Try again" the real count comes back. Driven through a stand-in server.
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { act, useState } from "react";
import { createRoot } from "react-dom/client";

const job = (id) => ({
  id, title: `Job ${id}`, company: `Co ${id}`, first_seen: new Date().toISOString(), last_seen: new Date().toISOString(),
  sources: [], required_skills: [], nice_skills: [], skills: [], skill_counts: {}, places: ["Berlin"], status: "open",
  repost_count: 0, german: null, production: null, degree: null, degree_requirement: null, degree_or_equivalent: false,
  seniority: null, read: true,
});

// The stand-in server: fails with a server error while `down`, else answers with three jobs.
let down = true;
vi.mock("./api.js", async (orig) => {
  const real = await orig();
  return {
    ...real,
    // No waits between tries: the test is about what the heading says after they run out.
    withRetry: (fn) => real.withRetry(fn, [0, 0], () => Promise.resolve()),
    api: {
      ...real.api,
      jobs: () => (down
        ? Promise.reject(Object.assign(new Error("server error"), { status: 500 }))
        : Promise.resolve({ jobs: [job(1), job(2), job(3)], total: 3 })),
      jobsByIds: (ids) => (down
        ? Promise.reject(Object.assign(new Error("server error"), { status: 500 }))
        : Promise.resolve({ jobs: ids.map(job) })),
      job: () => Promise.resolve(null),
      jobsMatching: () => Promise.resolve({ job_ids: [] }),
    },
  };
});

const { default: JobList } = await import("./JobList.jsx");

globalThis.IS_REACT_ACT_ENVIRONMENT = true;

const FILTERS = { cities: ["Berlin"], compare: false, seniorities: [], families: [], requirement: "required", window: "open",
  german: "any", degree: "any", production: "any", skillIds: [], query: "", text: "" };

let host, root;
function Page({ sort = null }) {
  const [filters, setFilters] = useState(FILTERS);
  return <JobList filters={filters} setFilters={setFilters} profile={null} taxonomy={{}} sortPick={sort} />;
}
const flush = () => act(async () => { for (let i = 0; i < 5; i++) await new Promise((r) => setTimeout(r, 0)); });
const heading = () => host.querySelector("#jobs-title").textContent;
const alert = () => host.querySelector('[role="alert"]')?.textContent ?? null;

beforeEach(() => {
  localStorage.clear();
  down = true;
  host = document.createElement("div"); document.body.appendChild(host); root = createRoot(host);
});
afterEach(() => { act(() => root.unmount()); host.remove(); });

describe("a failed job list load", () => {
  it("shows no job count in the heading", async () => {
    await act(async () => root.render(<Page />));
    await flush();
    expect(alert()).toMatch(/Couldn.t load the jobs/);
    expect(heading()).not.toMatch(/\d/);
    expect(heading()).not.toMatch(/0 jobs/);
    expect(heading()).toMatch(/Berlin/);
  });

  it("shows the real count again after a successful retry", async () => {
    await act(async () => root.render(<Page />));
    await flush();
    expect(heading()).not.toMatch(/\d/);
    down = false;
    const retry = [...host.querySelectorAll("button")].find((b) => b.textContent === "Try again");
    await act(async () => retry.click());
    await flush();
    expect(alert()).toBeNull();
    expect(heading()).toMatch(/^3 /);
  });
});

// HIR-1162: under Oldest or Company the foot counts the rows; a failed load left it
// reading "Showing 0 of 0" under the error.
describe.each(["oldest", "company"])("a failed load sorted by %s", (sort) => {
  const foot = () => host.querySelector(".jobs-foot").textContent;

  it("shows no count in the foot, and the real one after a retry", async () => {
    await act(async () => root.render(<Page sort={sort} />));
    await flush();
    expect(alert()).toMatch(/Couldn.t load the jobs/);
    expect(foot()).not.toMatch(/Showing/);
    down = false;
    const retry = [...host.querySelectorAll("button")].find((b) => b.textContent === "Try again");
    await act(async () => retry.click());
    await flush();
    expect(foot()).toContain("Showing 3 of 3");
  });
});

// HIR-1162: when the kept jobs could not be fetched, the Saved and Archived views read
// "Nothing archived" / "Nothing saved yet", though the ids were safe in this browser.
describe.each([
  ["Saved", "hiring-radar.saved.v1", /Couldn.t load your saved jobs/, /Nothing saved/, "Showing all 2 saved"],
  ["Archived", "hiring-radar.archived.v1", /Couldn.t load your archived jobs/, /Nothing archived/, "Showing all 2 archived"],
])("the %s view when its jobs fail to load", (name, key, failedText, emptyText, countText) => {
  const foot = () => host.querySelector(".jobs-foot").textContent;
  const open = () => [...host.querySelectorAll("button")].find((b) => b.textContent.startsWith(`${name} ·`));

  it("says it failed, shows no count, and Try again lists the jobs", async () => {
    localStorage.setItem(key, JSON.stringify([7, 8]));
    down = false;
    await act(async () => root.render(<Page />));
    await flush();
    down = true;
    await act(async () => open().click());
    await flush();
    expect(alert()).toMatch(failedText);
    expect(host.textContent).not.toMatch(emptyText);
    expect(foot()).not.toMatch(/Showing/);
    down = false;
    const retry = [...host.querySelectorAll("button")].find((b) => b.textContent === "Try again");
    await act(async () => retry.click());
    await flush();
    expect(alert()).toBeNull();
    expect(host.querySelectorAll(".row[data-job]")).toHaveLength(2);
    expect(foot()).toContain(countText);
  });
});

// HIR-1162 review: a later request that fills the failed ids (the kept list changed after
// the server came back) must clear the failure, not leave it above the listed jobs.
describe("a failed Saved view whose list changes after the server recovers", () => {
  it("lists the jobs with no alert and its count back", async () => {
    localStorage.setItem("hiring-radar.saved.v1", JSON.stringify([7, 8]));
    down = false;
    await act(async () => root.render(<Page />));
    await flush();
    down = true;
    await act(async () => [...host.querySelectorAll("button")].find((b) => b.textContent.startsWith("Saved ·")).click());
    await flush();
    expect(alert()).toMatch(/Couldn.t load your saved jobs/);
    down = false;
    localStorage.setItem("hiring-radar.saved.v1", JSON.stringify([7, 8, 9]));
    await act(async () => window.dispatchEvent(new StorageEvent("storage", { key: "hiring-radar.saved.v1" })));
    await flush();
    expect(host.querySelectorAll(".row[data-job]")).toHaveLength(3);
    expect(alert()).toBeNull();
    expect(host.querySelector(".jobs-foot").textContent).toContain("Showing all 3 saved");
  });
});

// HIR-1162 review: a failure for an id that has already left the list must not come back as
// "Couldn't load" when a later id is saved and is merely loading.
describe("a failed request for a saved id that has since been unsaved", () => {
  it("shows no alert while the next saved job loads", async () => {
    const key = "hiring-radar.saved.v1";
    const setSaved = (ids) => act(async () => {
      localStorage.setItem(key, JSON.stringify(ids));
      window.dispatchEvent(new StorageEvent("storage", { key }));
    });
    const foot = () => host.querySelector(".jobs-foot").textContent;
    const { api } = await import("./api.js");
    const held = [];
    const real = api.jobsByIds;
    api.jobsByIds = (ids) => new Promise((resolve, reject) => { held.push({ ids, resolve, reject }); });
    try {
      localStorage.setItem(key, JSON.stringify([7]));
      down = false;
      await act(async () => root.render(<Page />));
      await flush();
      await act(async () => [...host.querySelectorAll("button")].find((b) => b.textContent.startsWith("Saved ·")).click());
      await flush();
      held.shift().resolve({ jobs: [job(7)] });
      await flush();
      expect(foot()).toContain("Showing all 1 saved");
      await setSaved([7, 9]);
      await setSaved([7]);
      await flush();
      // every try for 9 fails (the stand-in retries at once, three tries in all)
      for (let i = 0; i < 3; i++) {
        const nine = held.shift();
        expect(nine.ids).toEqual([9]);
        await act(async () => nine.reject(Object.assign(new Error("server error"), { status: 500 })));
        await flush();
      }
      expect(held).toHaveLength(0);
      expect(alert()).toBeNull();
      expect(foot()).toContain("Showing all 1 saved");
      await setSaved([7, 10]);
      await flush();
      expect(alert()).toBeNull();
      const ten = held.shift();
      expect(ten.ids).toEqual([10]);
      await act(async () => ten.resolve({ jobs: [job(10)] }));
      await flush();
      expect(alert()).toBeNull();
      expect(foot()).toContain("Showing all 2 saved");
    } finally {
      api.jobsByIds = real;
    }
  });
});
