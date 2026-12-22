// @vitest-environment jsdom
// HIR-868: "Load more" stayed clickable while the next page was on its way. Each click
// asked for the page after the jobs already shown, so two quick clicks asked for the same
// page twice and both answers were added: 60 rows on screen, only 40 different jobs.
// The button now sends one request at a time and is marked busy until the answer is in.
// HIR-1070: marked with aria-disabled, never disabled. A focused button that disables
// itself drops keyboard focus to the page, and the next Enter opened the job at the j/k
// cursor instead of loading the next page.
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { act } from "react";
import { createRoot } from "react-dom/client";

const make = (id) => ({
  id, title: `Job ${id}`, company: `Co ${id}`, first_seen: new Date().toISOString(), last_seen: new Date().toISOString(),
  sources: [], required_skills: ["python"], nice_skills: [], skills: [], skill_counts: {}, places: ["Berlin"],
  status: "open", repost_count: 0, read: true,
});
let held = [];

// The first page answers at once; every later page waits until the test lets it go.
let waiting = [];
let calls = [];
let opened = [];
let failMore = false;   // later pages answer with a server error, every try
vi.mock("./api.js", async (orig) => {
  const real = await orig();
  return {
    ...real,
    // No waits between tries: a failing page runs out of them at once.
    withRetry: (fn) => real.withRetry(fn, [0, 0], () => Promise.resolve()),
    api: {
      ...real.api,
      jobs: (_f, { limit, offset }) => {
        calls.push(offset);
        const answer = { jobs: held.slice(offset, offset + limit), total: held.length, limit, offset };
        if (offset === 0) return Promise.resolve(answer);
        if (failMore) return Promise.reject(Object.assign(new Error("server error"), { status: 500 }));
        return new Promise((resolve) => { waiting.push(() => resolve(answer)); });
      },
      job: () => new Promise(() => {}),
      jobsMatching: () => Promise.resolve({ job_ids: [] }),
    },
  };
});

const { default: JobList } = await import("./JobList.jsx");

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
Element.prototype.scrollIntoView ??= () => {};   // j / k scroll the cursor row; jsdom has none
const FILTERS = { cities: ["Berlin"], compare: false, seniorities: [], families: [], requirement: "required", window: "open",
  german: "any", degree: "any", production: "any", skillIds: [], query: "", text: "" };

let host, root;
const flush = () => act(async () => { await new Promise((r) => setTimeout(r, 0)); });
const loadButton = () => [...host.querySelectorAll("button")].find((x) => x.textContent.startsWith("Load "));
const rowIds = () => [...host.querySelectorAll(".row[data-job]")].map((el) => el.getAttribute("data-job"));
const answerAll = async () => { const w = waiting; waiting = []; await act(async () => w.forEach((f) => f())); await flush(); };

beforeEach(async () => {
  localStorage.clear();
  waiting = []; calls = []; opened = []; failMore = false;
  held = Array.from({ length: 100 }, (_, i) => make(i + 1));
  host = document.createElement("div"); document.body.appendChild(host); root = createRoot(host);
  await act(async () => root.render(<JobList filters={FILTERS} setFilters={() => {}} profile={null} taxonomy={{}} sortPick="oldest" onOpen={(id) => opened.push(id)} />));
  await flush();
});
afterEach(() => { act(() => root.unmount()); host.remove(); });

describe("a double click on Load more (HIR-868)", () => {
  it("sends one request and adds each job once", async () => {
    expect(rowIds()).toHaveLength(20);
    const b = loadButton();
    await act(async () => { b.click(); b.click(); });
    await act(async () => loadButton()?.click());
    expect(calls).toEqual([0, 20]);
    await answerAll();
    const ids = rowIds();
    expect(ids).toHaveLength(40);
    expect(new Set(ids).size).toBe(40);
    expect(host.querySelector(".jobs-foot").textContent).toContain("Showing 40 of 100");
  });

  it("is marked busy while the page is on its way, and the next click asks for the page after", async () => {
    await act(async () => loadButton().click());
    expect(loadButton().getAttribute("aria-disabled")).toBe("true");
    await answerAll();
    expect(loadButton().getAttribute("aria-disabled")).toBe("false");
    await act(async () => loadButton().click());
    await answerAll();
    expect(calls).toEqual([0, 20, 40]);
    expect(new Set(rowIds()).size).toBe(60);
  });

  // HIR-1162 review: `/api/jobs` echoes the request's `offset` (0 on the first page).
  // Starting from that field made the first Load more fetch page 1 again, leaving the last
  // page unreachable ("Showing 80 of 80" for 100 jobs).
  it("loads all 100 jobs when the server echoes limit and offset, starting at offset 20", async () => {
    const answerEvery = async () => { while (waiting.length) await answerAll(); };
    await act(async () => loadButton().click());
    await answerEvery();
    expect(calls).toEqual([0, 20]);
    expect(host.querySelector(".jobs-foot").textContent).toContain("Showing 40 of 100");
    while (loadButton()) {
      await act(async () => loadButton().click());
      await answerEvery();
    }
    expect(calls).toEqual([0, 20, 40, 60, 80]);
    const ids = rowIds();
    expect(ids).toHaveLength(100);
    expect(new Set(ids).size).toBe(100);
    expect(host.querySelector(".jobs-foot").textContent).toContain("Showing 100 of 100");
  });
});

describe("Load more from the keyboard (HIR-1070)", () => {
  const enter = (el) => el.dispatchEvent(new KeyboardEvent("keydown", { key: "Enter", bubbles: true, cancelable: true }));
  // Enter on a focused button clicks it in a browser; jsdom does not, so the test does both.
  const pressEnter = async (el) => { await act(async () => { if (enter(el)) el.click(); }); };

  it("keeps focus on the button while loading, and the next Enter loads the next page", async () => {
    // j twice puts the list's cursor on a job: Enter on the page body would open it
    await act(async () => { window.dispatchEvent(new KeyboardEvent("keydown", { key: "j" })); });
    await act(async () => { window.dispatchEvent(new KeyboardEvent("keydown", { key: "j" })); });
    loadButton().focus();
    await pressEnter(loadButton());
    expect(loadButton().disabled).toBe(false);
    expect(document.activeElement).toBe(loadButton());
    await pressEnter(document.activeElement);   // pressed again while busy: nothing new is asked
    expect(calls).toEqual([0, 20]);
    await answerAll();
    expect(document.activeElement).toBe(loadButton());
    await pressEnter(document.activeElement);
    await answerAll();
    expect(calls).toEqual([0, 20, 40]);
    expect(new Set(rowIds()).size).toBe(60);
    expect(opened).toEqual([]);
  });

  // HIR-1162: the last page removes the button, and focus fell to the page: the next Enter
  // opened the job at the j/k cursor.
  it("after the last page, moves focus to the first job it added", async () => {
    held = held.slice(0, 25);
    await act(async () => root.unmount());
    root = createRoot(host);
    await act(async () => root.render(<JobList filters={FILTERS} setFilters={() => {}} profile={null} taxonomy={{}} sortPick="oldest" onOpen={(id) => opened.push(id)} />));
    await flush();
    await act(async () => { window.dispatchEvent(new KeyboardEvent("keydown", { key: "j" })); });
    loadButton().focus();
    await pressEnter(loadButton());
    await answerAll();
    expect(loadButton()).toBeUndefined();
    expect(document.activeElement.getAttribute("data-job")).toBe("21");
  });

  it("with nothing new to show, moves focus to the list's foot", async () => {
    held = held.slice(0, 25);
    await act(async () => root.unmount());
    root = createRoot(host);
    await act(async () => root.render(<JobList filters={FILTERS} setFilters={() => {}} profile={null} taxonomy={{}} sortPick="oldest" />));
    await flush();
    loadButton().focus();
    held = held.slice(0, 20);   // the five left closed before the click
    await pressEnter(loadButton());
    await answerAll();
    expect(loadButton()).toBeUndefined();
    expect(document.activeElement).toBe(host.querySelector(".jobs-foot"));
  });
});

describe("a job that arrives above the loaded rows before Load more (HIR-1162)", () => {
  // a page short by a repeat asks again from where it ended: answer until nothing waits
  const answerEvery = async () => { while (waiting.length) await answerAll(); };
  it("lists each job once, and the foot counts the rows", async () => {
    held = held.slice(0, 25);
    await act(async () => root.unmount());
    root = createRoot(host);
    await act(async () => root.render(<JobList filters={FILTERS} setFilters={() => {}} profile={null} taxonomy={{}} sortPick="oldest" />));
    await flush();
    expect(rowIds()).toHaveLength(20);
    held = [make(500), ...held];   // every job moves one place down
    await act(async () => loadButton().click());
    await answerEvery();
    const ids = rowIds();
    expect(new Set(ids).size).toBe(ids.length);
    expect(ids).toHaveLength(25);
    expect(ids).toContain("25");
    expect(host.querySelector(".jobs-foot").textContent).toContain("Showing 25 of 25");
    expect(loadButton()).toBeUndefined();
  });

  it("covers a still-present repeat in one request without double-counting it (HIR-1162, HIR-1247)", async () => {
    held = [make(500), ...held];
    await act(async () => loadButton().click());
    await answerEvery();
    expect(rowIds()).toHaveLength(40);
    await act(async () => loadButton().click());
    await answerEvery();
    const ids = rowIds();
    expect(ids).toHaveLength(60);
    expect(new Set(ids).size).toBe(60);
    // Page 3 overlaps by the 1 prior repeat (offset 40, limit 21) so a closed earlier job
    // cannot skip a row, while still loading all 20 new jobs in a single request.
    expect(calls).toEqual([0, 20, 40, 40]);
    expect(host.querySelector(".jobs-foot").textContent).toContain("Showing 60 of 100");
  });

  // HIR-1247: after a repeat is skipped, if the job that arrived above closes before the
  // next Load more, the server list shifts back up by one; asking from nextOffset skips a job.
  it("shows every remaining job once when the job that caused a repeat later closes (HIR-1247)", async () => {
    held = held.slice(0, 60);
    await act(async () => root.unmount());
    root = createRoot(host);
    await act(async () => root.render(<JobList filters={FILTERS} setFilters={() => {}} profile={null} taxonomy={{}} sortPick="oldest" />));
    await flush();
    expect(rowIds()).toHaveLength(20);
    held = [make(500), ...held];   // new job arrives above: page 2 hits repeat 20
    await act(async () => loadButton().click());
    await answerEvery();
    expect(rowIds()).toHaveLength(40);
    held = held.slice(1);          // job 500 closes: server list shifts back up by 1
    await act(async () => loadButton().click());
    await answerEvery();
    const ids = rowIds();
    expect(ids).toContain("41");
    expect(ids).toHaveLength(60);
    expect(new Set(ids).size).toBe(60);
    expect(loadButton()).toBeUndefined();
    expect(host.querySelector(".jobs-foot").textContent).toContain("Showing 60 of 60");
  });

  it("shows every remaining job once when multiple jobs arrive above and then close (HIR-1247)", async () => {
    held = held.slice(0, 60);
    await act(async () => root.unmount());
    root = createRoot(host);
    await act(async () => root.render(<JobList filters={FILTERS} setFilters={() => {}} profile={null} taxonomy={{}} sortPick="oldest" />));
    await flush();
    held = [make(501), make(502), make(503), ...held];
    await act(async () => loadButton().click());
    await answerEvery();
    expect(rowIds()).toHaveLength(40);
    held = held.slice(2);          // two of the three new jobs close
    await act(async () => loadButton().click());
    await answerEvery();
    const ids = rowIds();
    expect(ids).toContain("41");
    expect(ids).toContain("42");
    expect(ids).toHaveLength(60);
    expect(new Set(ids).size).toBe(60);
    expect(loadButton()).toBeUndefined();
    expect(host.querySelector(".jobs-foot").textContent).toContain("Showing 60 of 60");
  });

  it("terminates cleanly when every item on the next page is a repeat at end of list (HIR-1247)", async () => {
    held = held.slice(0, 25);
    await act(async () => root.unmount());
    root = createRoot(host);
    await act(async () => root.render(<JobList filters={FILTERS} setFilters={() => {}} profile={null} taxonomy={{}} sortPick="oldest" />));
    await flush();
    expect(rowIds()).toHaveLength(20);
    // Five new jobs arrive above while the five unloaded jobs at the bottom close:
    // offset 20 now returns only repeats [16..20] and reaches total.
    held = [make(501), make(502), make(503), make(504), make(505), ...held.slice(0, 20)];
    await act(async () => loadButton().click());
    await answerEvery();
    expect(rowIds()).toHaveLength(20);
    expect(loadButton()).toBeUndefined();
    expect(host.querySelector(".jobs-foot").textContent).toContain("Showing 20 of 20");
  });
});

describe("a Load more that fails (HIR-1162)", () => {
  const alert = () => host.querySelector('[role="alert"]')?.textContent ?? null;

  it("says it failed and offers Try again, which loads the page", async () => {
    failMore = true;
    await act(async () => loadButton().click());
    await flush();
    expect(alert()).toMatch(/Couldn.t load more jobs/);
    expect(rowIds()).toHaveLength(20);
    failMore = false;
    const retry = [...host.querySelectorAll("button")].find((b) => b.textContent === "Try again");
    await act(async () => retry.click());
    // the line stays, its Try again marked busy, until the page arrives (HIR-1162 review)
    expect(retry.isConnected).toBe(true);
    expect(retry.getAttribute("aria-disabled")).toBe("true");
    await answerAll();
    expect(rowIds()).toHaveLength(40);
    expect(alert()).toBeNull();
  });

  // HIR-1162 review: hiding the line at the click unmounted the focused Try again; focus fell
  // to the page and the next Enter opened the job at the j/k cursor (the HIR-1070 fault).
  it("keeps focus on Try again while the retry is on its way, and Enter opens nothing", async () => {
    const enter = (el) => el.dispatchEvent(new KeyboardEvent("keydown", { key: "Enter", bubbles: true, cancelable: true }));
    const pressEnter = async (el) => { await act(async () => { if (enter(el)) el.click(); }); };
    const tryAgain = () => [...host.querySelectorAll("button")].find((b) => b.textContent === "Try again");
    await act(async () => { window.dispatchEvent(new KeyboardEvent("keydown", { key: "j" })); });
    await act(async () => { window.dispatchEvent(new KeyboardEvent("keydown", { key: "j" })); });
    failMore = true;
    loadButton().focus();
    await pressEnter(loadButton());
    await flush();
    expect(alert()).toMatch(/Couldn.t load more jobs/);
    failMore = false;
    tryAgain().focus();
    await pressEnter(tryAgain());
    expect(document.activeElement).not.toBe(document.body);
    expect(document.activeElement).toBe(tryAgain());
    await pressEnter(document.activeElement);   // pressed again while busy: nothing new is asked
    expect(opened).toEqual([]);
    expect(calls.filter((o) => o === 20)).toHaveLength(4);   // three failed tries, one retry
    await answerAll();
    expect(rowIds()).toHaveLength(40);
    expect(document.activeElement).toBe(loadButton());
    expect(opened).toEqual([]);
  });
});
