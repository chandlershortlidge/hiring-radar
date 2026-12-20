// @vitest-environment jsdom
// HIR-852: a "Load more" answer that arrives after the filters or the sort changed belongs
// to the old search. Added to the new list, it put twenty of the old search's jobs under
// the new chips and switched the count and the city numbers back to the old totals. It is
// dropped instead. Driven through a stand-in server whose answers the test releases by hand.
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { act, useState } from "react";
import { createRoot } from "react-dom/client";

const make = (id) => ({
  id, title: `Job ${id}`, company: `Co ${id}`, first_seen: new Date().toISOString(), last_seen: new Date().toISOString(),
  sources: [], required_skills: [], nice_skills: [], skills: [], skill_counts: {}, places: ["Berlin"], status: "open",
  repost_count: 0, german: null, production: null, degree: null, degree_requirement: null, degree_or_equivalent: false,
  seniority: null, read: true,
});
const range = (from, n) => Array.from({ length: n }, (_, i) => make(from + i));

// Every request waits until the test answers it.
let pending = [];
vi.mock("./api.js", async (orig) => {
  const real = await orig();
  return {
    ...real,
    api: {
      ...real.api,
      jobs: (ask, opts) => new Promise((resolve) => pending.push({ ask, opts, resolve })),
      job: () => Promise.resolve(null),
      jobsMatching: () => Promise.resolve({ job_ids: [] }),
    },
  };
});

const { default: JobList } = await import("./JobList.jsx");

globalThis.IS_REACT_ACT_ENVIRONMENT = true;

const FILTERS = { cities: ["Berlin", "Munich"], compare: true, seniorities: [], families: [], requirement: "required",
  window: "open", german: "any", degree: "any", production: "any", skillIds: [], query: "", text: "" };

let host, root, setOuter;
function Page({ sortPick }) {
  const [filters, setFilters] = useState(FILTERS);
  setOuter = setFilters;
  return <JobList filters={filters} setFilters={setFilters} profile={null} taxonomy={{}} sortPick={sortPick} />;
}
const flush = () => act(async () => { await new Promise((r) => setTimeout(r, 0)); });
const answer = async (req, jobs, total, byCity) => {
  req.resolve({ jobs, total, limit: req.opts.limit, offset: req.opts.offset, city_split: { by_city: byCity, in_several: 0 } });
  await flush();
};
// The list's search box writes its text into the filters a quarter second after it first
// appears (a no-op while the two agree). A test that then changes the query from outside
// must let that timer fire first, or it writes the box's empty text back over the test's
// "x" and starts another first page mid-test: the cause of a 1-in-3 failure under load.
const letSearchBoxSettle = () => act(async () => { await new Promise((r) => setTimeout(r, 300)); });
const rows = () => [...host.querySelectorAll(".row")];
const title = () => host.querySelector("#jobs-title").textContent;
const button = (text) => [...host.querySelectorAll("button")].find((b) => b.textContent.includes(text));

beforeEach(() => {
  localStorage.clear();
  pending = [];
  host = document.createElement("div"); document.body.appendChild(host); root = createRoot(host);
});
afterEach(() => { act(() => root.unmount()); host.remove(); });

describe("a Load more answer for an old search", () => {
  for (const change of ["search", "sort"]) {
    it(`is dropped once the ${change} changes`, async () => {
      await act(async () => root.render(<Page sortPick="oldest" />));
      await letSearchBoxSettle();
      await answer(pending.shift(), range(1, 20), 40, { Berlin: 30, Munich: 15 });
      expect(rows()).toHaveLength(20);

      await act(async () => button("more").click());
      const old = pending.shift();
      expect(old.opts.offset).toBe(20);

      if (change === "search") await act(async () => setOuter((f) => ({ ...f, query: "x" })));
      else await act(async () => root.render(<Page sortPick="company" />));
      await answer(pending.shift(), range(101, 5), 5, { Berlin: 3, Munich: 2 });
      expect(rows()).toHaveLength(5);
      expect(pending).toHaveLength(0);   // no stray first page started behind the test

      await answer(old, range(21, 20), 40, { Berlin: 30, Munich: 15 });
      expect(rows()).toHaveLength(5);
      expect(rows().map((r) => r.textContent).join(" ")).not.toMatch(/Job 2[1-9]|Job 3\d|Job 40/);
      expect(title()).toMatch(/^5 /);
      expect(host.textContent).toContain("Berlin 3 + Munich 2");
      expect(host.textContent).not.toContain("Berlin 30");
    });
  }

  it("is still added when nothing changed", async () => {
    await act(async () => root.render(<Page sortPick="oldest" />));
    await answer(pending.shift(), range(1, 20), 40, { Berlin: 30, Munich: 15 });
    await act(async () => button("more").click());
    await answer(pending.shift(), range(21, 20), 40, { Berlin: 30, Munich: 15 });
    expect(rows()).toHaveLength(40);
  });

  // HIR-852 with HIR-868: the one-at-a-time guard is freed by the new search, so its own
  // Load more works at once, and the old answer cannot free it again mid-flight.
  it("frees the button for the new search and cannot free it again when it lands", async () => {
    await act(async () => root.render(<Page sortPick="oldest" />));
    await answer(pending.shift(), range(1, 20), 40, { Berlin: 30, Munich: 15 });
    await act(async () => button("more").click());
    const old = pending.shift();

    await act(async () => root.render(<Page sortPick="company" />));
    await answer(pending.shift(), range(101, 20), 40, { Berlin: 30, Munich: 15 });
    expect(button("more").getAttribute("aria-disabled")).toBe("false");

    await act(async () => button("more").click());
    const fresh = pending.shift();
    expect(fresh.opts.offset).toBe(20);

    await answer(old, range(21, 20), 40, { Berlin: 30, Munich: 15 });
    expect(rows()).toHaveLength(20);
    expect(button("more").getAttribute("aria-disabled")).toBe("true");

    await answer(fresh, range(121, 20), 40, { Berlin: 30, Munich: 15 });
    expect(rows()).toHaveLength(40);
    expect(button("more")?.getAttribute("aria-disabled") ?? "false").toBe("false");
  });
});

// HIR-1162: a job that arrived above the loaded rows pushes a repeat onto the next page. The
// repeat is skipped, but the heading keeps the server's total, so it still equals the city
// numbers beside it (HIR-663), which come from the same answer.
describe("a repeat skipped in compare mode", () => {
  it("keeps the heading's count equal to the city numbers", async () => {
    await act(async () => root.render(<Page />));
    await answer(pending.shift(), range(1, 20), 40, { Berlin: 25, Munich: 15 });
    expect(title()).toMatch(/^40 /);
    expect(host.textContent).toContain("Berlin 25 + Munich 15");

    await act(async () => button("more").click());
    await answer(pending.shift(), range(20, 20), 41, { Berlin: 26, Munich: 15 });   // job 20 again
    const rest = pending.shift();
    expect(rest.opts.offset).toBe(40);
    await answer(rest, [make(40)], 41, { Berlin: 26, Munich: 15 });

    const ids = rows().map((r) => r.getAttribute("data-job"));
    expect(ids).toHaveLength(40);
    expect(new Set(ids).size).toBe(40);
    expect(title()).toMatch(/^41 /);   // Berlin 26 + Munich 15, no job in both
    expect(host.textContent).toContain("Berlin 26 + Munich 15");
    expect(button("more")).toBeUndefined();
  });
});
