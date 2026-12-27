// @vitest-environment jsdom
// HIR-791: the number above the job list is the number of cards the list can show, and
// "No jobs match" never shows while a job is listed. Found by the persona walk-throughs
// on 13 Dec: "9 jobs" over 6 cards, and "1 of 1 jobs" above "No jobs match". The cause
// then was Best match leaving out jobs not seen listed lately while the count kept them
// (gone with HIR-788); these tests keep any such gap from coming back, in every sort,
// with Older open or folded. Driven through a stand-in server, as a visitor clicks.
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { act, useState } from "react";
import { createRoot } from "react-dom/client";
import { EMPTY } from "./profile.js";

const DAY = 24 * 60 * 60 * 1000;
const ago = (days) => new Date(Date.now() - days * DAY).toISOString();
const make = (id, o = {}) => ({
  id, title: `Job ${id}`, company: `Co ${id}`, first_seen: ago(2), last_seen: ago(0), sources: [],
  required_skills: ["python"], nice_skills: [], skills: [], skill_counts: {}, places: ["Berlin"], status: "open",
  repost_count: 0, german: null, production: null, degree: null, degree_requirement: null, degree_or_equivalent: false,
  seniority: null, read: true, ...o,
});

// What the stand-in server holds for the next render: every job in one page.
let held = [];
vi.mock("./api.js", async (orig) => {
  const real = await orig();
  return {
    ...real,
    api: {
      ...real.api,
      jobs: () => Promise.resolve({ jobs: held, total: held.length }),
      job: (id) => Promise.resolve(held.find((j) => j.id === id)),
      jobsByIds: (ids) => Promise.resolve({ jobs: held.filter((j) => ids.includes(j.id)) }),
      jobsMatching: () => Promise.resolve({ job_ids: [] }),
    },
  };
});

const { default: JobList } = await import("./JobList.jsx");

globalThis.IS_REACT_ACT_ENVIRONMENT = true;

const FILTERS = { cities: ["Berlin"], compare: false, seniorities: [], families: [], requirement: "required", window: "open",
  german: "any", degree: "any", production: "any", skillIds: [], query: "", text: "" };
const ME = { ...EMPTY, role: "Data scientist", skills: ["python", "sql"] };

let host, root;
function Page({ start, profile, sortPick }) {
  const [filters, setFilters] = useState(start);
  return <JobList filters={filters} setFilters={setFilters} profile={profile} taxonomy={{}} sortPick={sortPick} />;
}
const flush = () => act(async () => { await new Promise((r) => setTimeout(r, 0)); });
const land = async ({ start = FILTERS, profile = null, sortPick = null } = {}) => {
  await act(async () => root.render(<Page start={start} profile={profile} sortPick={sortPick} />));
  await flush();
};
const cards = () => host.querySelectorAll(".row").length;
const counted = () => Number(host.querySelector("#jobs-title").textContent.match(/^(\d+) /)?.[1]);
const sectionTotal = () => [...host.querySelectorAll(".age-count")]
  .reduce((n, el) => n + Number(el.textContent.match(/(\d+) job/)[1]), 0);
const empty = () => host.querySelector(".empty")?.textContent ?? null;
const button = (text) => [...host.querySelectorAll("button")].find((b) => b.textContent.includes(text));

beforeEach(() => {
  localStorage.clear();
  held = [];
  host = document.createElement("div"); document.body.appendChild(host); root = createRoot(host);
});
afterEach(() => { act(() => root.unmount()); host.remove(); });

describe("the count equals the cards", () => {
  // Lena's list: 9 jobs across the three age sections, three of them not seen listed for
  // weeks, one the model has not read yet. Under the old rule Best match showed 6.
  const lena = () => [
    make(1, { first_seen: ago(1) }),
    make(2, { first_seen: ago(12) }), make(3, { first_seen: ago(20), read: false, required_skills: [] }),
    make(4, { first_seen: ago(40) }), make(5, { first_seen: ago(50) }), make(6, { first_seen: ago(60) }),
    make(7, { first_seen: ago(45), last_seen: ago(30) }),
    make(8, { first_seen: ago(25), last_seen: ago(20) }),
    make(9, { first_seen: ago(3), last_seen: ago(3) }),
  ];

  it.each([
    ["Best match with a profile", { profile: ME }],
    ["Newest", { sortPick: "newest" }],
    ["Newest with a profile", { profile: ME, sortPick: "newest" }],
    ["Oldest", { sortPick: "oldest" }],
    ["Company", { sortPick: "company" }],
  ])("%s: 9 jobs, 9 cards, and the sections add up to 9", async (_label, opts) => {
    held = lena();
    await land(opts);
    expect(counted()).toBe(9);
    expect(cards()).toBe(9);
    if (host.querySelector(".age-count")) expect(sectionTotal()).toBe(9);
    expect(empty()).toBeNull();
  });

  it("holds for any mix of ages, last-seen dates and read states (seeded)", async () => {
    let seed = 791;
    const rand = () => { seed = (seed * 1103515245 + 12345) % 2 ** 31; return seed / 2 ** 31; };
    for (let round = 0; round < 12; round += 1) {
      const n = 1 + Math.floor(rand() * 15);
      held = Array.from({ length: n }, (_, i) => {
        const first = Math.floor(rand() * 90);
        return make(i + 1, { first_seen: ago(first), last_seen: ago(Math.floor(rand() * (first + 1))), read: rand() > 0.2 });
      });
      for (const opts of [{ profile: ME }, { sortPick: "newest" }]) {
        await act(async () => root.unmount());
        root = createRoot(host);
        await land(opts);
        expect([round, counted()]).toEqual([round, n]);
        expect([round, cards()]).toEqual([round, n]);
      }
    }
  });
});

describe("the empty message never sits under a listed job", () => {
  // Mia's search: one Werkstudent job, not seen listed for weeks.
  it("one job found: '1 job', its card, and no 'No jobs match'", async () => {
    held = [make(1, { title: "Werkstudent Data", first_seen: ago(40), last_seen: ago(25) })];
    await land({ start: { ...FILTERS, query: "Werkstudent" }, profile: ME });
    expect(host.querySelector("#jobs-title").textContent).toMatch(/^1 job · /);
    expect(cards()).toBe(1);
    expect(empty()).toBeNull();
  });

  it("every job under a folded Older: the header still lists them, so no 'No jobs match'", async () => {
    held = [make(1, { first_seen: ago(40) }), make(2, { first_seen: ago(50) })];
    await land({ sortPick: "newest" });
    await act(async () => button("Hide").click());
    await flush();
    expect(cards()).toBe(0);
    expect(sectionTotal()).toBe(2);
    expect(button("Show")).toBeTruthy();
    expect(empty()).toBeNull();
  });

  it("still says 'No jobs match' when nothing matches", async () => {
    held = [];
    await land();
    expect(counted()).toBe(0);
    expect(empty()).toMatch(/^No jobs match/);
  });
});

describe("one job is '1 job'", () => {
  it("the list's count line", async () => {
    const { countLine } = await import("./JobList.jsx");
    expect(countLine(1, "all", ["Berlin"]).count).toBe("1 job");
    expect(countLine(1, "open", ["Berlin"]).count).toBe("1 open job");
    expect(countLine(2, "all", ["Berlin"]).count).toBe("2 jobs");
    expect(countLine(0, "all", ["Berlin"]).count).toBe("0 jobs");
  });

  it("the query row's count", async () => {
    const { JobCount } = await import("./QueryFilters.jsx");
    const show = async (counts, filtered) => {
      await act(async () => root.render(<JobCount counts={counts} filtered={filtered} profile={ME} onShowAll={() => {}} onAddProfile={() => {}} />));
      return host.querySelector(".qcount b").textContent;
    };
    expect(await show({ total: 1, all: 1 }, true)).toBe("1 of 1 job");
    expect(await show({ total: 1, all: 4 }, true)).toBe("1 of 4 jobs");
    expect(await show({ total: 1, all: 1 }, false)).toBe("1 job");
  });

  it("the market heading without a profile omits the competing job count (HIR-1312)", async () => {
    const { marketHeading } = await import("./MarketTab.jsx");
    expect(marketHeading({ place: "Berlin", role: "Data scientist", profile: null, data: { total: 1, skills: [] } }))
      .toBe("Berlin · Data scientist");
  });
});

// HIR-886: the "Showing X of Y" foot leaves out archived jobs, as the heading does. It
// shows in the sorts without age sections (Oldest, Most reposted, Company A–Z).
describe("the foot's total equals the heading's", () => {
  const foot = () => host.querySelector(".jobs-foot").textContent;
  const archive = (ids) => localStorage.setItem("hiring-radar.archived.v1", JSON.stringify(ids));

  it("one matching job, archived: '0 jobs' and 'Showing 0 of 0'", async () => {
    held = [make(1)];
    archive([1]);
    await land({ sortPick: "company" });
    expect(counted()).toBe(0);
    expect(foot()).toContain("Showing 0 of 0");
  });

  it.each(["oldest", "reposts", "company"])("%s: two jobs, one archived: '1 job' and 'Showing 1 of 1'", async (sortPick) => {
    held = [make(1), make(2)];
    archive([2]);
    await land({ sortPick });
    expect(counted()).toBe(1);
    expect(cards()).toBe(1);
    expect(foot()).toContain("Showing 1 of 1");
  });
});
