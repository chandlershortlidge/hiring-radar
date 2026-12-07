// @vitest-environment jsdom
// HIR-694 (docs/city-page-ux-spec.md §2): a job-list row makes you curious; the opened job
// gives the facts. A row is the title, company · age with the match pill at the end of that
// line, and one line of the job's summary. No tags, no "Not specified", no salary, and a
// visitor with no profile gets one CV card above the rows instead of a pill on each.
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { act } from "react";
import { createRoot } from "react-dom/client";

const JOBS = [
  { id: 1, title: "AI Engineer", company: "Levio", summary: "Builds web apps for public-sector clients. Small team.", required_skills: ["python"] },
  { id: 2, title: "ML Engineer", company: "Acme", summary: null, required_skills: ["python"] },
];
vi.mock("./api.js", async (orig) => {
  const real = await orig();
  return {
    ...real,
    api: {
      ...real.api,
      // last_seen is now: with a profile the list opens on Best match, which keeps only the
      // jobs seen listed lately.
      jobs: () => Promise.resolve({ jobs: JOBS.map((j) => ({ first_seen: "2026-12-01T00:00:00+00:00", last_seen: new Date().toISOString(), sources: [], status: "open", nice_skills: [], ...j })), total: JOBS.length }),
      job: () => new Promise(() => {}),
    },
  };
});

const { default: JobList, Row } = await import("./JobList.jsx");
const { EMPTY } = await import("./profile.js");

globalThis.IS_REACT_ACT_ENVIRONMENT = true;

let box, root;
beforeEach(() => { box = document.createElement("div"); document.body.append(box); root = createRoot(box); });
afterEach(() => { act(() => root.unmount()); box.remove(); });
const draw = (el) => act(() => root.render(el));

const job = (extra = {}) => ({ id: 7, title: "Senior AI Engineer", company: "Funk Gruppe", city: "Berlin", status: "open",
  first_seen: "2026-11-20T08:00:00+00:00", sources: [], required_skills: ["python", "rag"], nice_skills: [],
  seniority: null, work_mode: null, german: "required", summary: "Builds agent workflows for an insurance broker.", ...extra });
const me = { ...EMPTY, skills: ["python"] };

describe("a list row", () => {
  it("has no tags and never says 'Not specified', whatever the job leaves out", () => {
    draw(<Row job={job()} profile={null} taxonomy={{}} />);
    expect(box.querySelector(".tag, .tags")).toBeNull();
    expect(box.textContent).not.toContain("Not specified");
    expect(box.textContent).not.toContain("German required");
  });

  it("is the title, company · age, and the summary line, in that order", () => {
    draw(<Row job={job()} profile={null} taxonomy={{}} />);
    const parts = [...box.querySelector(".row").children].map((c) => c.className);
    expect(parts).toEqual(["ti", "by", "sum"]);
    expect(box.querySelector(".by").textContent).toMatch(/^Funk Gruppe · .+ ago$/);
    expect(box.querySelector(".sum").textContent).toBe("Builds agent workflows for an insurance broker.");
  });

  it("shows no third line and no placeholder for a job not summarised yet", () => {
    for (const summary of [null, undefined, "", "  "]) {
      draw(<Row job={job({ summary })} profile={null} taxonomy={{}} />);
      expect(box.querySelector(".sum")).toBeNull();
      expect([...box.querySelector(".row").children].map((c) => c.className)).toEqual(["ti", "by"]);
    }
  });

  it("puts the match pill at the end of the company line, with a profile", () => {
    draw(<Row job={job()} profile={me} taxonomy={{}} />);
    const pill = box.querySelector(".by .fit");
    expect(pill.textContent).toBe("50% match");
    expect(box.querySelector(".by").lastElementChild).toBe(pill);
  });

  it("keeps 'Low match' under 30%", () => {
    draw(<Row job={job({ required_skills: ["python", "a", "b", "c"] })} profile={me} taxonomy={{}} />);
    expect(box.querySelector(".by .fit").textContent).toBe("Low match");
  });

  it("shows no salary on a US row, stated or not", () => {
    draw(<Row job={job({ city: "San Francisco", salary: { min: 200000, max: 250000, currency: "USD", period: "year" } })} profile={null} taxonomy={{}} />);
    expect(box.textContent).not.toMatch(/\$|Salary/);
  });

  it("says a closed job is closed after its age", () => {
    draw(<Row job={job({ status: "closed" })} profile={null} taxonomy={{}} />);
    expect(box.querySelector(".by").textContent).toMatch(/ago · Closed$/);
  });
});

describe("the list's CV card", () => {
  const FILTERS = { cities: ["Berlin"], compare: false, seniorities: [], families: [], requirement: "required", window: "open",
    german: "any", degree: "any", production: "any", skillIds: [], query: "", text: "" };
  const list = async (profile) => {
    await act(async () => root.render(<JobList filters={FILTERS} setFilters={() => {}} profile={profile} taxonomy={{}} />));
    await act(async () => { await new Promise((r) => setTimeout(r, 0)); });
  };

  it("sits once, above the first row, without a profile", async () => {
    await list(null);
    const rows = box.querySelector(".rows");
    expect(rows.querySelectorAll(".cv-nudge")).toHaveLength(1);
    expect(rows.firstElementChild.className).toBe("cv-nudge");
    expect(rows.querySelectorAll(".row")).toHaveLength(2);
    expect(rows.textContent).not.toContain("Add profile to see match");
  });

  it("is absent with a profile", async () => {
    await list(me);
    expect(box.querySelector(".cv-nudge")).toBeNull();
    expect(box.querySelectorAll(".row")).toHaveLength(2);
  });
});
