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
      job: () => new Promise(() => {}),
    },
  };
});

const { default: JobList, PHONE } = await import("./JobList.jsx");

globalThis.IS_REACT_ACT_ENVIRONMENT = true;

const FILTERS = { cities: ["Berlin"], compare: false, seniorities: [], families: [], requirement: "required", window: "open",
  german: "any", degree: "any", production: "any", skillIds: [], query: "", text: "" };

// Where the pane's top sits on screen, as the browser would report it after the list is
// hidden: the toolbar and filters above it are 620 px tall (Mia's phone, HIR-798).
const PANE_TOP_ON_PAGE = 620;

let host, root, page, scrolls, wide;
function Page({ start }) {
  const [openId, setOpenId] = useState(start);
  page = { openId };
  return <JobList filters={FILTERS} setFilters={() => {}} profile={null} taxonomy={{}}
    openId={openId} onOpen={setOpenId} onClose={() => setOpenId(null)} />;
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
