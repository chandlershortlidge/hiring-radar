// @vitest-environment jsdom
// HIR-625: the city page's job pane is never blank while the list has rows. It shows the
// address's job or the last clicked one while that job is in the list, else the first row;
// a sort or filter change moves it to the first job of the new list and drops the job the
// address named. Driven through a stand-in server and a stand-in address (the `openId` the
// page hands the list), the way a visitor clicks.
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { act, useState } from "react";
import { createRoot } from "react-dom/client";

const LISTS = {
  newest: [{ id: 3, title: "Newest A" }, { id: 2, title: "Newest B" }, { id: 1, title: "Newest C" }],
  oldest: [{ id: 1, title: "Newest C" }, { id: 2, title: "Newest B" }, { id: 3, title: "Newest A" }],
  company: [{ id: 9, title: "Off page one" }],
};
const served = (f, sort) => {
  const all = (LISTS[sort] || []).map((j) => ({ company: "Co", first_seen: "2026-12-01T00:00:00+00:00", sources: [], ...j }));
  const jobs = f.query ? all.filter((j) => j.title.includes(f.query)) : all;
  return { jobs, total: jobs.length };
};

vi.mock("./api.js", async (orig) => {
  const real = await orig();
  return {
    ...real,
    api: {
      ...real.api,
      jobs: (f, { sort }) => Promise.resolve(served(f, sort)),
      job: () => new Promise(() => {}),   // the pane's detail never arrives; its title is enough
    },
  };
});

const { default: JobList } = await import("./JobList.jsx");

globalThis.IS_REACT_ACT_ENVIRONMENT = true;

const FILTERS = { cities: ["Berlin"], compare: false, seniorities: [], families: [], requirement: "required", window: "open",
  german: "any", degree: "any", production: "any", skillIds: ["python"], query: "", text: "" };

let host, root, page;
// The page around the list: it owns the address's job and the filters, as App does.
function Page({ start }) {
  const [openId, setOpenId] = useState(start);
  const [filters, setFilters] = useState(FILTERS);
  page = { openId, setFilters };
  return <JobList filters={filters} setFilters={setFilters} profile={null} taxonomy={{}}
    openId={openId} onOpen={setOpenId} onClose={() => setOpenId(null)} />;
}
const flush = () => act(async () => { await new Promise((r) => setTimeout(r, 0)); });
const land = async (start = null) => { await act(async () => root.render(<Page start={start} />)); await flush(); };
const paneTitle = () => host.querySelector(".pane #job-title")?.textContent ?? null;
const pane = () => host.querySelector(".pane").textContent;
const sortBy = async (value) => {
  const sel = host.querySelector("#sort");
  await act(async () => { sel.value = value; sel.dispatchEvent(new Event("change", { bubbles: true })); });
  await flush();
};
const click = async (title) => {
  const row = [...host.querySelectorAll(".row")].find((r) => r.textContent.includes(title));
  await act(async () => row.click());
  await flush();
};

beforeEach(() => { host = document.createElement("div"); document.body.appendChild(host); root = createRoot(host); });
afterEach(() => { act(() => root.unmount()); host.remove(); });

describe("the job pane always shows a job while the list has rows", () => {
  it("shows the first job on landing with no job in the address", async () => {
    await land();
    expect(paneTitle()).toBe("Newest A");
  });

  it("keeps the address's job on landing when it is in the list", async () => {
    await land(2);
    expect(paneTitle()).toBe("Newest B");
  });

  it("shows the first job, not a blank pane, for an address whose job is not in the list", async () => {
    await land(42);
    expect(paneTitle()).toBe("Newest A");
  });

  it("moves to the first job of the new list on a sort change and drops the address's job", async () => {
    await land(2);
    await sortBy("company");                 // job 2 is not in this list: this was the blank pane
    expect(paneTitle()).toBe("Off page one");
    expect(page.openId).toBe(null);
  });

  it("moves to the first job on a sort change even when the clicked job is still in the list", async () => {
    await land();
    await click("Newest B");
    expect(paneTitle()).toBe("Newest B");
    expect(page.openId).toBe(2);
    await sortBy("oldest");
    expect(paneTitle()).toBe("Newest C");
    expect(page.openId).toBe(null);
  });

  it("keeps a job clicked after the change", async () => {
    await land();
    await sortBy("oldest");
    await click("Newest A");
    expect(paneTitle()).toBe("Newest A");
    expect(page.openId).toBe(3);
  });

  it("moves to the first job when a filter changes (a skill filter removed)", async () => {
    await land();
    await click("Newest C");
    await act(async () => page.setFilters((f) => ({ ...f, skillIds: [] })));
    await flush();
    expect(paneTitle()).toBe("Newest A");
    expect(page.openId).toBe(null);
  });

  it("moves to the first job when the search narrows the list", async () => {
    await land();
    await click("Newest A");
    await act(async () => page.setFilters((f) => ({ ...f, query: "B" })));
    await flush();
    expect(paneTitle()).toBe("Newest B");
    expect(page.openId).toBe(null);
  });

  it("moves off the clicked job when Saved is toggled", async () => {
    await land();
    await click("Newest B");
    await act(async () => host.querySelector(".saved-toggle").click());
    await flush();
    expect(page.openId).toBe(null);
    expect(pane()).not.toContain("Pick a job");
  });

  it("says nothing in the pane when the list is empty; the list's own message is enough", async () => {
    await land();
    await act(async () => page.setFilters((f) => ({ ...f, query: "nothing matches" })));
    await flush();
    expect(host.querySelectorAll(".row").length).toBe(0);
    expect(host.querySelector(".rows").textContent).toContain("No jobs match");
    expect(pane()).toBe("");
  });
});
