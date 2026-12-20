// @vitest-environment jsdom
// HIR-669: the profile drawer's "Show my jobs" lands on the job list sorted by Best match,
// also when the visitor had picked another sort before. The page asks for it by setting the
// list's sort pick from outside; this pins that the list follows.
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { act, useState } from "react";
import { createRoot } from "react-dom/client";

// Every sort the list asked the server for, oldest first.
const sorts = [];
vi.mock("./api.js", async (orig) => {
  const real = await orig();
  const jobs = [{ id: 1, title: "A job", company: "Co", first_seen: "2026-12-01T00:00:00+00:00", last_seen: new Date().toISOString(), sources: [] }];
  return { ...real, api: { ...real.api, jobs: (_f, o) => { sorts.push(o?.sort); return Promise.resolve({ jobs, total: 1 }); }, job: () => new Promise(() => {}) } };
});
const { default: JobList, MATCH } = await import("./JobList.jsx");

globalThis.IS_REACT_ACT_ENVIRONMENT = true;

const FILTERS = { cities: ["Berlin"], compare: false, seniorities: [], families: [], requirement: "required", window: "open",
  german: "any", degree: "any", production: "any", skillIds: [], query: "", text: "" };
const PROFILE = { role: "AI engineer", seniority: ["mid"], languages: ["English"], degree: "", degree_field: "", production: false, skills: ["python"] };

let host, root, page;
function Page() {
  const [pick, setPick] = useState(null);
  const [profile, setProfile] = useState(PROFILE);
  page = { setPick, setProfile };
  return <JobList filters={FILTERS} setFilters={() => {}} profile={profile} taxonomy={{}} sortPick={pick} onSortPick={setPick}
    onOpen={() => {}} onClose={() => {}} />;
}
const flush = () => act(async () => { await new Promise((r) => setTimeout(r, 0)); });
const sort = () => host.querySelector("#sort").value;
const pickSort = async (value) => {
  const sel = host.querySelector("#sort");
  await act(async () => { sel.value = value; sel.dispatchEvent(new Event("change", { bubbles: true })); });
  await flush();
};

beforeEach(async () => {
  sorts.length = 0;
  host = document.createElement("div"); document.body.appendChild(host); root = createRoot(host);
  await act(async () => root.render(<Page />)); await flush();
});
afterEach(() => { act(() => root.unmount()); host.remove(); });

describe("a sort asked for from outside the list", () => {
  it("switches a list the visitor had set to Newest back to Best match", async () => {
    expect(sort()).toBe(MATCH);
    await pickSort("newest");
    expect(sort()).toBe("newest");
    await act(async () => page.setPick(MATCH)); await flush();
    expect(sort()).toBe(MATCH);
  });

  it("keeps Best match when the profile is cleared and a new one saved", async () => {
    await act(async () => page.setPick(MATCH)); await flush();
    await act(async () => page.setProfile(null)); await flush();
    expect(sort()).toBe("newest");
    await act(async () => page.setProfile(PROFILE)); await flush();
    expect(sort()).toBe(MATCH);
  });

  // HIR-565: signing out (or clearing the profile) while on Best match asked the server for
  // sort=match once before the list fell back to Newest; the server knows no such sort and
  // answered 422, a failed request in the visitor's browser. Best match is sorted here, so
  // the server is only ever asked for one of its own sorts.
  it("never asks the server for the Best match sort, also when the profile goes", async () => {
    await act(async () => page.setPick(MATCH)); await flush();
    await act(async () => page.setProfile(null)); await flush();
    expect(sort()).toBe("newest");
    expect(sorts.length).toBeGreaterThan(0);
    expect(sorts).not.toContain(MATCH);
  });
});
