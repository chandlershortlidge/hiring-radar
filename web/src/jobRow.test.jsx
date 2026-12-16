// @vitest-environment jsdom
// HIR-694 (docs/city-page-ux-spec.md §2): a job-list row makes you curious; the opened job
// gives the facts. A row is the title, company · age with the match pill at the end of that
// line, and one line of the job's summary. No tags, no "Not specified", and a visitor with
// no profile gets one CV card above the rows instead of a pill on each. A US job's stated
// pay sits between company and age (HIR-695).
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

  // HIR-738: the pill is a tiny ring filled to the match, with the words beside it; no
  // plum band classes. "Low match" is greyed, and its ring still shows the real share.
  const arcOf = (pill) => Number(pill.querySelector(".mini-ring .arc").getAttribute("stroke-dasharray").split(" ")[0]);
  it("draws a tiny ring filled to the match, with no colour band", () => {
    draw(<Row job={job()} profile={me} taxonomy={{}} />);
    const pill = box.querySelector(".by .fit");
    expect(pill.className).toBe("fit");
    expect(pill.querySelector("svg.mini-ring").getAttribute("aria-hidden")).toBe("true");
    expect(arcOf(pill)).toBeCloseTo(0.5 * 2 * Math.PI * 7, 1);
  });

  it("greys 'Low match' and keeps its ring at the real share", () => {
    draw(<Row job={job({ required_skills: ["python", "a", "b", "c"] })} profile={me} taxonomy={{}} />);
    const pill = box.querySelector(".by .fit");
    expect(pill.className).toBe("fit low");
    expect(arcOf(pill)).toBeCloseTo(0.25 * 2 * Math.PI * 7, 1);
  });

  // HIR-695: a US row shows the pay its posting states, between company and age, in the
  // Salary box's words; no pay or an EU job shows nothing there.
  const PAY = { min: 180000, max: 220000, currency: "USD", period: "year" };

  it("shows a US job's stated pay between company and age", () => {
    draw(<Row job={job({ company: "OpenAI", city: "San Francisco", salary: PAY })} profile={null} taxonomy={{}} />);
    expect(box.querySelector(".by").textContent).toMatch(/^OpenAI · \$180k–220k · .+ ago$/);
  });

  it("shows company · age only on a US job that states no pay", () => {
    draw(<Row job={job({ company: "OpenAI", city: "San Francisco", salary: null })} profile={null} taxonomy={{}} />);
    expect(box.querySelector(".by").textContent).toMatch(/^OpenAI · [^·]+ ago$/);
    expect(box.textContent).not.toMatch(/\$|Salary|Not specified|not stated/i);
  });

  it("shows no pay on an EU job, even when its posting states one", () => {
    draw(<Row job={job({ city: "Berlin", salary: { min: 70000, max: 90000, currency: "EUR", period: "year" } })} profile={null} taxonomy={{}} />);
    expect(box.querySelector(".by").textContent).toMatch(/^Funk Gruppe · [^·]+ ago$/);
    expect(box.textContent).not.toContain("€");
  });

  it("keeps the pay and the age outside the part that shortens, and the pill last", () => {
    draw(<Row job={job({ company: "A Very Long Company Name Incorporated", city: "San Francisco", salary: PAY })} profile={me} taxonomy={{}} />);
    expect(box.querySelector(".by-co").textContent).toBe("A Very Long Company Name Incorporated");
    expect(box.querySelector(".by-rest").textContent).toMatch(/^ · \$180k–220k · .+ ago$/);
    expect(box.querySelector(".by").lastElementChild).toBe(box.querySelector(".by .fit"));
  });

  it("says a closed US job is closed after the pay and age", () => {
    draw(<Row job={job({ city: "San Francisco", salary: PAY, status: "closed" })} profile={null} taxonomy={{}} />);
    expect(box.querySelector(".by").textContent).toMatch(/^Funk Gruppe · \$180k–220k · .+ ago · Closed$/);
  });

  it("says a closed job is closed after its age", () => {
    draw(<Row job={job({ status: "closed" })} profile={null} taxonomy={{}} />);
    expect(box.querySelector(".by").textContent).toMatch(/ago · Closed$/);
  });
});

describe("the job list's top", () => {
  const FILTERS = { cities: ["Berlin"], compare: false, seniorities: [], families: [], requirement: "required", window: "open",
    german: "any", degree: "any", production: "any", skillIds: [], query: "", text: "" };
  const list = async (profile) => {
    await act(async () => root.render(<JobList filters={FILTERS} setFilters={() => {}} profile={profile} taxonomy={{}} />));
    await act(async () => { await new Promise((r) => setTimeout(r, 0)); });
  };

  // HIR-698: the card over the list is gone, with or without a profile; the opened job's
  // match box is the one invitation. The list holds rows and nothing else.
  it.each([["without", null], ["with", me]])("is absent %s a profile: the list is rows only", async (_, profile) => {
    await list(profile);
    const rows = box.querySelector(".rows");
    expect(rows.querySelectorAll(".cv-nudge")).toHaveLength(0);
    // HIR-741: under Newest (no profile) the rows sit in age sections; under Best match (a
    // profile) they are one list with no sections (HIR-662). Besides the section headers
    // there is nothing but rows.
    const items = [...rows.children].flatMap((c) => (c.className === "age-section" ? [...c.children] : [c]));
    expect(items.map((c) => c.className.split(" ")[0]).filter((c) => c !== "age-head")).toEqual(["row", "row"]);
    expect(rows.querySelectorAll(".age-section").length > 0).toBe(profile === null);
    expect(rows.textContent).not.toContain("Find your best match");
    expect(rows.textContent).not.toContain("Upload your CV");
  });
});
