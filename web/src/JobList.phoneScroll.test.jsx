// @vitest-environment jsdom
// HIR-798: on a phone the opened job replaces the list. Tapping a row far down the list
// used to leave the page where the row had been, so the visitor landed under the filters
// or at the bottom of the page. Opening a job there now puts the pane's top at the top of
// the screen, and "Back to the list" returns to where the list was. A wide screen, and a
// job opened from the address on landing, leave the scroll alone.
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { act, useState } from "react";
import { createRoot } from "react-dom/client";

const JOBS = [3, 2, 1].map((id) => ({ id, title: `Job ${id}`, company: "Co", first_seen: "2026-12-01T00:00:00+00:00", sources: [] }));

vi.mock("./api.js", async (orig) => {
  const real = await orig();
  return {
    ...real,
    api: {
      ...real.api,
      jobs: () => Promise.resolve({ jobs: JOBS, total: JOBS.length }),
      job: vi.fn(() => new Promise(() => {})),
    },
  };
});

const { default: JobList, PHONE } = await import("./JobList.jsx");
const { api } = await import("./api.js");

globalThis.IS_REACT_ACT_ENVIRONMENT = true;

const FILTERS = { cities: ["Berlin"], compare: false, seniorities: [], families: [], requirement: "required", window: "open",
  german: "any", degree: "any", production: "any", skillIds: [], query: "", text: "" };

// Where the pane's top sits on screen, as the browser would report it after the list is
// hidden: the toolbar and filters above it are 620 px tall (Mia's phone, HIR-798).
const PANE_TOP_ON_PAGE = 620;

// shrinkTo: where the browser puts the scroll once the list is hidden and the page is only
// as tall as the job (HIR-1159: a row tapped after "Load more" sat below that height).
let host, root, page, scrolls, wide, shrinkTo;
function Page({ start }) {
  const [openId, setOpenId] = useState(start);
  const [filters, setFilters] = useState(FILTERS);
  // Picking another city: the address changes city and drops the job in one step, and the
  // page goes to the top (App.jsx goMarket).
  const goCity = (city) => { window.scrollTo(0, 0); setFilters((f) => ({ ...f, cities: [city] })); setOpenId(null); };
  page = { openId, setFilters, goCity };
  const open = (id) => { if (shrinkTo !== null) window.scrollY = Math.min(window.scrollY, shrinkTo); setOpenId(id); };
  return <JobList filters={filters} setFilters={setFilters} profile={null} taxonomy={{}}
    openId={openId} onOpen={open} onClose={() => setOpenId(null)} />;
}
const flush = () => act(async () => { await new Promise((r) => setTimeout(r, 0)); });
const land = async (start = null) => { await act(async () => root.render(<Page start={start} />)); await flush(); };
const scrollTo = (y) => { window.scrollY = y; };
const tap = async (title) => {
  const row = [...host.querySelectorAll(".row")].find((r) => r.textContent.includes(title));
  await act(async () => row.click());
  await flush();
};
const back = async () => {
  await act(async () => host.querySelector(".pane-back").click());
  await flush();
};

beforeEach(() => {
  wide = false;
  shrinkTo = null;
  localStorage.clear();
  scrolls = [];
  window.matchMedia = (q) => ({ matches: q === PHONE && !wide, media: q, addEventListener() {}, removeEventListener() {} });
  Object.defineProperty(window, "scrollY", { value: 0, writable: true, configurable: true });
  window.scrollTo = (x, y) => { scrolls.push(y); window.scrollY = y; };
  vi.spyOn(Element.prototype, "getBoundingClientRect").mockImplementation(function () {
    const top = this.classList?.contains("pane") ? PANE_TOP_ON_PAGE - window.scrollY : 0;
    return { top, bottom: top, left: 0, right: 0, width: 0, height: 0, x: 0, y: top };
  });
  host = document.createElement("div"); document.body.appendChild(host); root = createRoot(host);
});
afterEach(() => { act(() => root.unmount()); host.remove(); vi.restoreAllMocks(); delete window.matchMedia; });

describe("on a phone, a tapped job is what is on screen", () => {
  it("only requests detail while the pane is visible, including across resizes", async () => {
    api.job.mockClear();
    const media = new EventTarget();
    media.matches = true;
    window.matchMedia = () => media;
    await land();
    expect(api.job).not.toHaveBeenCalled();
    const resize = (phone) => act(() => {
      media.matches = phone;
      media.dispatchEvent(new Event("change"));
    });
    resize(false);
    expect(api.job.mock.calls).toEqual([[3]]);
    resize(true);
    await tap("Job 1");
    await back();
    await act(async () => page.goCity("Munich"));
    expect(api.job.mock.calls).toEqual([[3], [1]]);
  });

  it("scrolls the opened job's top to the top of the screen, from far down the list", async () => {
    await land();
    scrollTo(2400);                          // the visitor scrolled down the list to tap
    await tap("Job 1");
    expect(page.openId).toBe(1);
    expect(scrolls).toEqual([PANE_TOP_ON_PAGE]);
    expect(host.querySelector(".pane #job-title")?.textContent).toBe("Job 1");
  });

  it("scrolls down past the filters when the job is tapped near the top", async () => {
    await land();
    await tap("Job 3");
    expect(window.scrollY).toBe(PANE_TOP_ON_PAGE);
  });

  it("returns to the same place in the list on Back to the list", async () => {
    await land();
    scrollTo(2400);
    await tap("Job 1");
    scrollTo(900);                           // reading down the job's description
    await back();
    expect(page.openId).toBe(null);
    expect(window.scrollY).toBe(2400);
  });

  it("leaves the scroll alone for a job opened from the address on landing", async () => {
    await land(2);
    expect(scrolls).toEqual([]);
  });
});

describe("on a wide screen the list and the job sit side by side", () => {
  it("leaves the scroll alone when a job is opened and closed", async () => {
    wide = true;
    await land();
    scrollTo(2400);
    await tap("Job 1");
    expect(page.openId).toBe(1);
    await back();
    expect(page.openId).toBe(null);
    expect(scrolls).toEqual([]);
  });
});

// HIR-1159: the three ways back that went wrong after HIR-798, and an older one from archive.
describe("on a phone, leaving a job lands where the visitor expects", () => {
  it("returns to the tapped row's place even when the job is shorter than the list was", async () => {
    await land();
    scrollTo(4200);                          // job 40, after one "Load more"
    shrinkTo = 1900;                         // the opened job's page is only this tall
    await tap("Job 1");
    await back();
    expect(window.scrollY).toBe(4200);
  });

  it("ends at the top of the new city's page when another city is picked", async () => {
    await land();
    scrollTo(1100);
    await tap("Job 1");
    await act(async () => page.goCity("San Francisco"));
    await flush();
    expect(page.openId).toBe(null);
    expect(window.scrollY).toBe(0);
  });

  it("does not move the page when a search closes the job", async () => {
    await land();
    scrollTo(1100);
    await tap("Job 1");
    scrollTo(0);                             // back up to the search box
    await act(async () => page.setFilters((f) => ({ ...f, query: "engineer" })));
    await flush();
    expect(page.openId).toBe(null);
    expect(window.scrollY).toBe(0);
  });

  it("archiving the first row while only the list shows opens no job", async () => {
    await land();
    const button = host.querySelector(".row .row-archive");
    await act(async () => button.click());
    await flush();
    expect(page.openId).toBe(null);
    expect(scrolls).toEqual([]);
  });

  it("archiving the opened job still moves to the next one", async () => {
    await land();
    await tap("Job 3");
    const button = host.querySelector(".row.open .row-archive");
    await act(async () => button.click());
    await flush();
    expect(page.openId).toBe(2);
  });
});
