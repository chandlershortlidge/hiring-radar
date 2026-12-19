// @vitest-environment jsdom
// HIR-1071: "Load N more" counted the jobs this visitor had archived on pages not loaded yet.
// With 25 jobs and the last five archived, the foot read "Load 5 more / Showing 20 of 20"
// and the click added nothing. The button now leaves archived jobs out, as the count and the
// foot do, and a click adds exactly the number it names: when the server's next page holds
// archived jobs, the list asks again for the ones still missing. Offsets stay the server's.
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { act } from "react";
import { createRoot } from "react-dom/client";

const make = (id) => ({
  id, title: `Job ${id}`, company: `Co ${id}`, first_seen: new Date().toISOString(), last_seen: new Date().toISOString(),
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
        return Promise.resolve({ jobs: held.slice(offset, offset + limit), total: held.length });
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

const land = async (n, gone) => {
  held = range(1, n).map(make);
  archived = gone;
  localStorage.setItem("hiring-radar.archived.v1", JSON.stringify(gone));
  await act(async () => root.render(<JobList filters={FILTERS} setFilters={() => {}} profile={null} taxonomy={{}} sortPick="oldest" onOpen={() => {}} />));
  await flush();
};
const click = async () => { await act(async () => loadButton().click()); await flush(); };

beforeEach(() => {
  localStorage.clear();
  calls = [];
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
    // The first answer was all archived, so the list asked again from where it ended.
    expect(calls).toEqual([[0, 20], [20, 5], [25, 5]]);
    expect(loadButton()).toBeUndefined();
    expect(foot()).toContain("Showing 25 of 25");
  });

  it("fills a page that came back partly archived, and the next button counts from the server's offset", async () => {
    await land(50, [22, 24]);
    expect(loadButton().textContent).toBe("Load 20 more");
    await click();
    expect(rowIds()).toHaveLength(40);
    expect(rowIds()).not.toContain(22);
    expect(calls).toEqual([[0, 20], [20, 20], [40, 2]]);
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
});
