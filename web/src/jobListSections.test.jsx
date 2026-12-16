// @vitest-environment jsdom
// HIR-741 (docs/city-page-ux-spec.md §8a): what the city page's job list draws with the age
// sections under Newest — the section headers and their counts, Older open until Hide —
// and, since HIR-662, Best match as one list in match order with no sections; the opened job
// on the first row, "based on your filters" beside the sort, and no note under the list.
//
// The server is stubbed with the Berlin list Chandler looked at on 10 Dec: three jobs this
// week, two this month, five older. Dates are relative to the moment the test runs.
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { act } from "react";
import { createRoot } from "react-dom/client";

const DAY = 24 * 60 * 60 * 1000;
const iso = (days) => new Date(Date.now() - days * DAY).toISOString();
let JOBS = [];
const posting = (id, company, days, required) => ({ id, title: `Role ${id}`, company, summary: null, first_seen: iso(days),
  last_seen: iso(0), sources: [], status: "open", nice_skills: [], read: true, required_skills: required });
const BERLIN = [
  posting(1, "Qorelo", 1, ["python", "rag", "sql", "docker", "llms", "go"]),        // 4/6 = 67%
  posting(2, "Merantix", 3, ["python", "rag", "sql", "go"]),                         // 75%
  posting(3, "Stealth", 3, ["python", "rag"]),                                       // 100%, short
  posting(4, "Melodic", 8, ["go", "java"]),                                          // no pill
  posting(5, "Doctolib", 21, ["python"]),                                            // 100%
  posting(6, "PharmaHera", 56, ["python", "rag", "sql", "go"]),
  posting(7, "Tesla", 42, ["python", "go"]),
  posting(8, "Clera", 35, ["python", "rag", "go"]),
  posting(9, "eGroup", 42, ["python", "go", "java"]),
  posting(10, "Almedia", 56, ["python", "go", "java", "c"]),
];
vi.mock("./api.js", async (orig) => {
  const real = await orig();
  return { ...real, api: { ...real.api,
    jobs: () => Promise.resolve({ jobs: JOBS, total: JOBS.length }),
    job: () => new Promise(() => {}),
  } };
});

const { default: JobList } = await import("./JobList.jsx");
const { EMPTY } = await import("./profile.js");

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
const me = { ...EMPTY, skills: ["python", "rag", "sql", "llms"], seniority: ["junior"] };
const FILTERS = { cities: ["Berlin"], compare: false, seniorities: [], families: [], requirement: "required", window: "open",
  german: "any", degree: "any", production: "any", skillIds: [], query: "", text: "" };

let box, root, tools;
beforeEach(() => {
  JOBS = BERLIN;
  box = document.createElement("div"); tools = document.createElement("div");
  document.body.append(box, tools); root = createRoot(box);
});
afterEach(() => { act(() => root.unmount()); box.remove(); tools.remove(); });

const list = async (props = {}) => {
  await act(async () => root.render(<JobList filters={FILTERS} setFilters={() => {}} profile={me} taxonomy={{}}
    cityHead={{ tools, fit: null }} {...props} />));
  await act(async () => { await new Promise((r) => setTimeout(r, 0)); });
};
const heads = () => [...box.querySelectorAll(".age-head")].map((h) => h.textContent);
const companies = () => [...box.querySelectorAll(".rows .row")].map((r) => r.textContent.match(/(Qorelo|Merantix|Stealth|Melodic|Doctolib|PharmaHera|Tesla|Clera|eGroup|Almedia)/)[1]);

describe("Best match, one list in match order across all ages (HIR-662)", () => {
  it("draws no age sections and orders every job by its match", async () => {
    await list();
    expect(heads()).toEqual([]);
    // 100, 100, 75, 75, 67, 67, 50, 33, 25, then the job with no pill.
    expect(companies()).toEqual(["Stealth", "Doctolib", "Merantix", "PharmaHera", "Qorelo",
      "Clera", "Tesla", "eGroup", "Almedia", "Melodic"]);
  });

  it("opens the first row of the list in the pane", async () => {
    await list();
    const first = box.querySelector(".rows .row");
    expect(first.className).toContain("open");
    expect(first.textContent).toContain("Stealth");
  });

  it("has no note under the list about which jobs Best match orders", async () => {
    await list();
    expect(box.querySelector(".jobs-foot").textContent).not.toContain("Best match orders");
    expect(box.querySelector(".jobs-foot").textContent).not.toContain("Showing");
  });
});

describe("the job list in age sections, under Newest", () => {
  it("draws This week, This month and an open Older, each with its count (HIR-756)", async () => {
    await list({ profile: null });
    expect(heads()).toEqual(["This week · 3 jobs", "This month · 2 jobs", "Older · 5 jobsHide ▴"]);
  });

  it("Hide folds Older, Show opens it again", async () => {
    await list({ profile: null });
    const older = box.querySelector("button.age-head");
    expect(older.getAttribute("aria-expanded")).toBe("true");
    await act(async () => older.click());
    expect(box.querySelector("button.age-head").textContent).toContain("Show ▾");
    expect(companies()).toHaveLength(5);
    await act(async () => box.querySelector("button.age-head").click());
    expect(companies().slice(5)).toEqual(["PharmaHera", "Tesla", "Clera", "eGroup", "Almedia"]);
  });

  it("leaves out a section with no jobs", async () => {
    JOBS = BERLIN.filter((j) => j.id >= 5);
    await list({ profile: null });
    expect(heads().map((h) => h.split(" ·")[0])).toEqual(["This month", "Older"]);
  });
});

describe("\"based on your filters\" beside the sort", () => {
  it("shows when a filter is on, right after the sort control", async () => {
    await list({ filtered: true });
    const head = box.querySelector(".jobs-head.city .l");
    expect([...head.children].map((c) => c.id || c.className)).toEqual(["jobs-title", "sr", "sort", "based-on"]);
    expect(head.querySelector(".based-on").textContent).toBe("based on your filters");
  });

  it("is absent with no filter on", async () => {
    await list({ filtered: false });
    expect(box.querySelector(".based-on")).toBeNull();
  });

  it("shows for a chip or a selected skill too", async () => {
    await list({ filters: { ...FILTERS, skillIds: ["python"] } });
    expect(box.querySelector(".based-on")).not.toBeNull();
  });
});

it("Newest uses the same sections, newest first inside each", async () => {
  await list({ profile: null });
  expect(heads().map((h) => h.split(" ·")[0])).toEqual(["This week", "This month", "Older"]);
  expect(companies()).toEqual(["Qorelo", "Merantix", "Stealth", "Melodic", "Doctolib",
    "PharmaHera", "Tesla", "Clera", "eGroup", "Almedia"]);
});
