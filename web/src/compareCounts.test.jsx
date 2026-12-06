// @vitest-environment jsdom
// HIR-663, found by the persona walk-throughs: on Compare, "Berlin · 20 jobs" and "Munich ·
// 7 jobs" sat over a list of "25 open jobs" with nothing saying why; the city list counted
// every family's jobs beside a page of one family; after a filter change the list kept the
// old answer's rows ("German required" jobs under a "German: not required" chip) until the
// new one came; and Compare opened a Berlin visitor on Berlin vs San Francisco.
//
// Does NOT cover: the server's split and per-family counts, tested in tests/test_queries.py.
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { act, useState } from "react";
import { createRoot } from "react-dom/client";
import { compareOther } from "./format.js";

// A stand-in server whose answers arrive only when the test says so.
const pending = [];
vi.mock("./api.js", async (orig) => {
  const real = await orig();
  return {
    ...real,
    api: {
      ...real.api,
      jobs: (f) => new Promise((resolve) => pending.push({ f, resolve })),
      job: () => new Promise(() => {}),
    },
  };
});

const { default: JobList, countLine } = await import("./JobList.jsx");
const { default: CityPicker } = await import("./CityPicker.jsx");

globalThis.IS_REACT_ACT_ENVIRONMENT = true;

const FILTERS = { cities: ["Berlin", "Munich"], compare: true, seniorities: [], families: [], requirement: "required", window: "open",
  german: "any", degree: "any", production: "any", skillIds: [], query: "", text: "" };
const job = (id, title) => ({ id, title, company: "Co", first_seen: "2026-12-01T00:00:00+00:00", sources: [] });

let host, root, page;
function Page() {
  const [filters, setFilters] = useState(FILTERS);
  page = { setFilters };
  return <JobList filters={filters} setFilters={setFilters} profile={null} taxonomy={{}} openId={null} onOpen={() => {}} onClose={() => {}} />;
}
const flush = () => act(async () => { await new Promise((r) => setTimeout(r, 0)); });
const answer = async (body) => { await act(async () => pending.at(-1).resolve(body)); await flush(); };
const titles = () => [...host.querySelectorAll(".row")].map((r) => r.textContent);
const heading = () => host.querySelector("#jobs-title").textContent;

beforeEach(() => { pending.length = 0; host = document.createElement("div"); document.body.appendChild(host); root = createRoot(host); });
afterEach(() => { act(() => root.unmount()); host.remove(); });

describe("the job list never shows the last filters' rows under new chips", () => {
  it("empties as soon as a filter changes, and fills with the new answer", async () => {
    await act(async () => root.render(<Page />));
    await answer({ jobs: [job(1, "German required job")], total: 1 });
    expect(titles().join()).toContain("German required job");

    await act(async () => page.setFilters((f) => ({ ...f, german: "not_required" })));
    await flush();
    expect(pending.at(-1).f.german).toBe("not_required");   // asked, not yet answered
    expect(titles()).toEqual([]);
    expect(heading()).toContain("Loading jobs");
    expect(host.textContent).not.toContain("No jobs match");  // loading is not empty

    await answer({ jobs: [job(2, "English only job")], total: 1 });
    expect(titles().join()).toContain("English only job");
    expect(titles().join()).not.toContain("German required job");
  });

  it("says how many jobs are in both compared cities, and each city's number", async () => {
    await act(async () => root.render(<Page />));
    await answer({ jobs: [job(1, "A")], total: 25, city_split: { by_city: { Berlin: 20, Munich: 7 }, in_several: 2 } });
    expect(heading()).toBe("25 open jobs (2 listed in both cities) · Berlin 20 + Munich 7");
  });
});

describe("countLine", () => {
  it("adds up: 20 + 7 - 2 listed in both = 25", () => {
    const l = countLine(25, "open", ["Berlin", "Munich"], { by_city: { Berlin: 20, Munich: 7 }, in_several: 2 });
    expect(l).toEqual({ count: "25 open jobs (2 listed in both cities)", scope: "Berlin 20 + Munich 7" });
  });

  it("says nothing extra when no job is in two cities, or for one city", () => {
    expect(countLine(27, "open", ["Berlin", "Munich"], { by_city: { Berlin: 20, Munich: 7 }, in_several: 0 }).count).toBe("27 open jobs");
    expect(countLine(20, "open", ["Berlin"], undefined)).toEqual({ count: "20 open jobs", scope: "Berlin" });
    expect(countLine(9, "all", [], undefined)).toEqual({ count: "9 jobs", scope: "all cities" });
  });

  it("names three cities as more than one of them", () => {
    expect(countLine(10, "open", ["Berlin", "Munich", "Hamburg"], { by_city: { Berlin: 6, Munich: 4, Hamburg: 1 }, in_several: 1 }).count)
      .toBe("10 open jobs (1 listed in more than one of these cities)");
  });
});

describe("the city list says whose jobs it counts", () => {
  it("heads its counts with the family on screen", async () => {
    await act(async () => root.render(<CityPicker value="berlin" counts={{ Berlin: 16, Munich: 62 }} countsLabel="ML Engineer jobs"
      recent={[]} onPick={() => {}} onRequestCity={() => {}} />));
    await act(async () => host.querySelector("button.qb-btn").click());
    expect(host.querySelector(".pop-cols").textContent).toBe("ML Engineer jobs");
    const munich = [...host.querySelectorAll(".pop-opt")].find((o) => o.textContent.includes("Munich"));
    expect(munich.querySelector(".n").textContent).toBe("62");
  });
});

describe("Compare's second city", () => {
  const counts = { Berlin: 300, Munich: 156, Frankfurt: 84, Hamburg: 40, "San Francisco": 900, London: 120 };
  it("is the next-largest German city for a Berlin visitor, not San Francisco", () => {
    expect(compareOther("Berlin", counts)).toBe("Munich");
    expect(compareOther("Munich", counts)).toBe("Berlin");
  });
  it("stays in the visitor's country elsewhere too", () => {
    expect(compareOther("New York", counts)).toBe("San Francisco");
  });
  it("is the busiest city anywhere when the visitor's is alone in its country", () => {
    expect(compareOther("London", counts)).toBe("San Francisco");
  });
});

// HIR-676: a city's column count on Compare can be lower than its number in the job list
// (the counts leave out short postings, sales roles and carried-over jobs, and a selected
// skill narrows only the list), so the line under the chart says so.
describe("the Compare chart says why its column counts can be lower than the list's", () => {
  it("names what the counts leave out, under the chart", async () => {
    const { default: CompareChart, COMPARE_LEAVES_OUT } = await import("./CompareChart.jsx");
    const data = { city_totals: { Berlin: 20, Munich: 7 }, skills: [{ skill_id: "s1", display: "Python", by_city: { Berlin: 10, Munich: 3 } }] };
    await act(async () => root.render(<CompareChart data={data} selected={[]} onSelect={() => {}} cities={["Berlin", "Munich"]}
      note="Share of each city's open jobs listing the skill as required." />));
    expect(host.textContent).toContain("Berlin · 20 jobs");
    const note = host.querySelector(".chart-note").textContent;
    expect(note).toBe(`Share of each city's open jobs listing the skill as required. ${COMPARE_LEAVES_OUT}`);
    for (const why of ["very short postings", "sales roles", "first version of the tracker", "selected skill"]) expect(note).toContain(why);
  });
});
