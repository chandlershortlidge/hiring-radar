// @vitest-environment jsdom
// HIR-885: under Newest the list loads 20 jobs at a time, and each age section's count
// (This week · This month · Older) used to count only the jobs loaded so far: Berlin opened
// on "This week · 20 jobs" over a week of many more, and a list of 245 on "Older · 15 jobs".
// A section's count now shows only once all its jobs are in hand, so no section count is
// partial and the counts never add up to more than the number above the list.
// Driven through a stand-in server that pages like /api/jobs (limit, offset, total).
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { act } from "react";
import { createRoot } from "react-dom/client";

const DAY = 24 * 60 * 60 * 1000;
const ago = (days) => new Date(Date.now() - days * DAY).toISOString();
const make = (id, days) => ({
  id, title: `Job ${id}`, company: `Co ${id}`, first_seen: ago(days), last_seen: ago(0), sources: [],
  required_skills: ["python"], nice_skills: [], skills: [], skill_counts: {}, places: ["Berlin"], status: "open",
  repost_count: 0, read: true,
});
// `count` jobs `days` old, ids from `from`.
const batch = (from, count, days) => Array.from({ length: count }, (_, i) => make(from + i, days));

let held = [];   // the server's whole list, newest first
vi.mock("./api.js", async (orig) => {
  const real = await orig();
  return {
    ...real,
    api: {
      ...real.api,
      jobs: (_f, { limit, offset }) => Promise.resolve({ jobs: held.slice(offset, offset + limit), total: held.length }),
      job: () => new Promise(() => {}),
      jobsMatching: () => Promise.resolve({ job_ids: [] }),
    },
  };
});

const { default: JobList } = await import("./JobList.jsx");

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
const FILTERS = { cities: ["Berlin"], compare: false, seniorities: [], families: [], requirement: "required", window: "open",
  german: "any", degree: "any", production: "any", skillIds: [], query: "", text: "" };

let host, root;
const flush = () => act(async () => { await new Promise((r) => setTimeout(r, 0)); });
const land = async () => {
  await act(async () => root.render(<JobList filters={FILTERS} setFilters={() => {}} profile={null} taxonomy={{}} />));
  await flush();
};
const heads = () => [...host.querySelectorAll(".age-head")].map((h) => h.textContent.replace(/(Hide ▴|Show ▾)$/, ""));
const counted = () => Number(host.querySelector("#jobs-title").textContent.match(/^(\d+) /)[1]);
const sectionTotal = () => [...host.querySelectorAll(".age-count")]
  .reduce((n, el) => n + Number(el.textContent.match(/(\d+) job/)[1]), 0);
const loadMore = async () => {
  const b = [...host.querySelectorAll("button")].find((x) => x.textContent.startsWith("Load "));
  await act(async () => b.click());
  await flush();
};

beforeEach(() => {
  localStorage.clear();
  host = document.createElement("div"); document.body.appendChild(host); root = createRoot(host);
});
afterEach(() => { act(() => root.unmount()); host.remove(); });

describe("an age section's count is the whole section or nothing (HIR-885)", () => {
  it("Berlin: a first page all from this week shows This week with no count, not '20 jobs'", async () => {
    held = [...batch(1, 30, 2), ...batch(31, 10, 50)];
    await land();
    expect(counted()).toBe(40);
    expect(heads()).toEqual(["This week "]);
    expect(heads().join()).not.toContain("20 jobs");
  });

  it("a list of 245: This week and This month are whole on the first page, Older waits", async () => {
    held = [...batch(1, 2, 1), ...batch(3, 3, 14), ...batch(6, 240, 60)];
    await land();
    expect(heads()).toEqual(["This week · 2 jobs", "This month · 3 jobs", "Older "]);
    // Folding Older leaves no "Older · 15 jobs" beside "245 jobs".
    await act(async () => host.querySelector("button.age-head").click());
    expect(heads()).toEqual(["This week · 2 jobs", "This month · 3 jobs", "Older "]);
  });

  it("the count appears once the list has loaded past the section, and every count is whole", async () => {
    held = [...batch(1, 30, 2), ...batch(31, 10, 50)];
    await land();
    await loadMore();   // 40 of 40 in hand
    expect(heads()).toEqual(["This week · 30 jobs", "Older · 10 jobs"]);
    expect(sectionTotal()).toBe(counted());
  });

  it("never adds up to more than the number above the list, page by page", async () => {
    held = [...batch(1, 25, 3), ...batch(26, 25, 20), ...batch(51, 25, 45)];
    await land();
    for (let page = 0; page < 4; page += 1) {
      expect(sectionTotal()).toBeLessThanOrEqual(counted());
      for (const h of heads()) {
        const [label, n] = h.split(" · ");
        if (!n) continue;
        const whole = { "This week": 25, "This month": 25, Older: 25 }[label];
        expect([label, Number(n.match(/\d+/)[0])]).toEqual([label, whole]);
      }
      if ([...host.querySelectorAll("button")].some((x) => x.textContent.startsWith("Load "))) await loadMore();
    }
    expect(heads()).toEqual(["This week · 25 jobs", "This month · 25 jobs", "Older · 25 jobs"]);
  });
});
