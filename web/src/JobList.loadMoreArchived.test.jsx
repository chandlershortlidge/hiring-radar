// @vitest-environment jsdom
// HIR-1071: "Load N more" counted the jobs this visitor had archived on pages not loaded yet.
// With 25 jobs and the last five archived, the foot read "Load 5 more / Showing 20 of 20"
// and the click added nothing. The button now leaves archived jobs out, as the count and the
// foot do, and a click adds exactly the number it names: when the server's next page holds
// archived jobs, the list asks again for the ones still missing. Offsets stay the server's.
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { act } from "react";
import { createRoot } from "react-dom/client";

let age = 0;   // days since every job was first seen: 90 puts them all in Older
const make = (id) => ({
  id, title: `Job ${id}`, company: `Co ${id}`, first_seen: new Date(Date.now() - age * 86400000).toISOString(),
  last_seen: new Date().toISOString(),
  sources: [], required_skills: ["python"], nice_skills: [], skills: [], skill_counts: {}, places: ["Berlin"],
  status: "open", repost_count: 0, read: true,
});
let held = [];
let archived = [];
let calls = [];
vi.mock("./api.js", async (orig) => {
  const real = await orig();
  return {
    ...real,
    api: {
      ...real.api,
      jobs: (_f, { limit, offset }) => {
        calls.push([offset, limit]);
        return Promise.resolve({ jobs: held.slice(offset, offset + limit), total: held.length, limit, offset });
      },
      job: () => new Promise(() => {}),
      jobsMatching: () => Promise.resolve({ job_ids: archived, by_city: {} }),
    },
  };
});

const { default: JobList } = await import("./JobList.jsx");

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
Element.prototype.scrollIntoView ??= () => {};
const FILTERS = { cities: ["Berlin"], compare: false, seniorities: [], families: [], requirement: "required", window: "open",
  german: "any", degree: "any", production: "any", skillIds: [], query: "", text: "" };

let host, root;
const flush = () => act(async () => { await new Promise((r) => setTimeout(r, 0)); });
const loadButton = () => [...host.querySelectorAll("button")].find((x) => x.textContent.startsWith("Load "));
const rowIds = () => [...host.querySelectorAll(".row[data-job]")].map((el) => Number(el.getAttribute("data-job")));
const foot = () => host.querySelector(".jobs-foot").textContent;
const range = (a, b) => Array.from({ length: b - a + 1 }, (_, i) => a + i);

const land = async (n, gone, sortPick = "oldest") => {
  held = range(1, n).map(make);
  archived = gone;
  localStorage.setItem("hiring-radar.archived.v1", JSON.stringify(gone));
  await act(async () => root.render(<JobList filters={FILTERS} setFilters={() => {}} profile={null} taxonomy={{}} sortPick={sortPick} onOpen={() => {}} />));
  await flush();
};
const click = async () => { await act(async () => loadButton().click()); await flush(); };

beforeEach(() => {
  localStorage.clear();
  calls = [];
  age = 0;
  host = document.createElement("div"); document.body.appendChild(host); root = createRoot(host);
});
afterEach(() => { act(() => root.unmount()); host.remove(); });

describe("Load more leaves out archived jobs (HIR-1071)", () => {
  it("shows no button when every job not yet loaded is archived", async () => {
    await land(25, range(21, 25));
    expect(rowIds()).toHaveLength(20);
    expect(loadButton()).toBeUndefined();
    expect(foot()).toContain("Showing 20 of 20");
  });

  it("names only the jobs that will appear, and a click adds exactly them", async () => {
    await land(30, range(21, 25));
    expect(loadButton().textContent).toBe("Load 5 more");
    await click();
    expect(rowIds()).toEqual([...range(1, 20), ...range(26, 30)]);
    // One request, sized to cover the five archived jobs ahead as well as the five shown.
    expect(calls).toEqual([[0, 20], [20, 20]]);
    expect(loadButton()).toBeUndefined();
    expect(foot()).toContain("Showing 25 of 25");
  });

  it("fills a page that came back partly archived, and the next button counts from the server's offset", async () => {
    await land(50, [22, 24]);
    expect(loadButton().textContent).toBe("Load 20 more");
    await click();
    expect(rowIds()).toHaveLength(40);
    expect(rowIds()).not.toContain(22);
    // Sized for the 20 shown plus the 2 archived ahead, and kept up to the 20th shown job.
    expect(calls).toEqual([[0, 20], [20, 22]]);
    expect(loadButton().textContent).toBe("Load 8 more");
    await click();
    expect(rowIds()).toHaveLength(48);
    expect(calls.at(-1)).toEqual([42, 8]);
    expect(loadButton()).toBeUndefined();
  });

  it("with nothing archived, a click is one request for the number on the button", async () => {
    await land(30, []);
    expect(loadButton().textContent).toBe("Load 10 more");
    await click();
    expect(calls).toEqual([[0, 20], [20, 10]]);
    expect(rowIds()).toHaveLength(30);
  });

  it("costs one request, not one per job, behind a long run of archived jobs", async () => {
    await land(171, range(21, 170));
    expect(loadButton().textContent).toBe("Load 1 more");
    await click();
    expect(calls).toEqual([[0, 20], [20, 151]]);
    expect(rowIds()).toEqual([...range(1, 20), 171]);
    expect(loadButton()).toBeUndefined();
  });

  it("keeps the answer up to the promised job, and the next click starts right after it", async () => {
    // 21-25 archived, then 26-60 shown: a click asks for 20 + 5 and keeps 21-45 of them.
    await land(60, range(21, 25));
    await click();
    expect(calls).toEqual([[0, 20], [20, 25]]);
    expect(rowIds()).toEqual([...range(1, 20), ...range(26, 45)]);
    expect(loadButton().textContent).toBe("Load 15 more");
    await click();
    expect(calls.at(-1)).toEqual([45, 15]);
    expect(rowIds()).toHaveLength(55);
    expect(new Set(rowIds()).size).toBe(55);
  });

  it("with Newest, a section counts its jobs when only archived jobs are left unloaded", async () => {
    age = 90;
    await land(25, range(21, 25), "newest");
    expect(loadButton()).toBeUndefined();
    const heads = [...host.querySelectorAll(".age-count")].map((el) => el.textContent);
    expect(heads).toEqual(["· 20 jobs"]);
  });
});
