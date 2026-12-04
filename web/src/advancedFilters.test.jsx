// @vitest-environment jsdom
// HIR-189: the posting-text search is back, in an "Advanced filters" panel beside the job
// list's company-and-title search. Driven through a stand-in server, the way a visitor
// types: the words reach the request, the button says a filter is set, the empty list
// names the words as the reason, and Clear takes the filter off at once.
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { act, useState } from "react";
import { createRoot } from "react-dom/client";

const asked = [];
const JOBS = [{ id: 1, title: "AI Engineer", company: "Co", first_seen: "2026-12-01T00:00:00+00:00", sources: [] }];
vi.mock("./api.js", async (orig) => {
  const real = await orig();
  return {
    ...real,
    api: {
      ...real.api,
      // The server's rule in miniature: a job matches when the posting has every word.
      jobs: (f) => {
        asked.push(f.text);
        const jobs = f.text.trim() ? [] : JOBS;
        return Promise.resolve({ jobs, total: jobs.length });
      },
      job: () => new Promise(() => {}),
    },
  };
});

const { default: JobList, emptyMessage } = await import("./JobList.jsx");

globalThis.IS_REACT_ACT_ENVIRONMENT = true;

const FILTERS = { cities: ["Berlin"], compare: false, seniorities: [], families: [], requirement: "required", window: "open",
  german: "any", degree: "any", production: "any", skillIds: [], query: "", text: "" };

let host, root, page;
function Page() {
  const [filters, setFilters] = useState(FILTERS);
  page = { filters, setFilters };
  return <JobList filters={filters} setFilters={setFilters} profile={null} taxonomy={{}} />;
}
const flush = () => act(async () => { await new Promise((r) => setTimeout(r, 0)); });
const wait = (ms) => act(async () => { await new Promise((r) => setTimeout(r, ms)); });
const toggle = () => host.querySelector(".adv-toggle");
const box = () => host.querySelector("#jd");
const empty = () => host.querySelector(".empty")?.textContent ?? null;
const type = async (value) => {
  const input = box();
  const setter = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value").set;
  await act(async () => { setter.call(input, value); input.dispatchEvent(new Event("input", { bubbles: true })); });
  await wait(300);   // past the quarter-second the box waits after the last key
  await flush();
};

beforeEach(async () => {
  asked.length = 0;
  host = document.createElement("div"); document.body.append(host); root = createRoot(host);
  await act(async () => root.render(<Page />));
  await flush();
});
afterEach(() => { act(() => root.unmount()); host.remove(); });

describe("the posting-text search in Advanced filters", () => {
  it("is closed at first, with no second search box beside the company-and-title one", () => {
    expect(toggle().textContent).toBe("Advanced filters");
    expect(toggle().getAttribute("aria-expanded")).toBe("false");
    expect(box()).toBeNull();
    expect(host.querySelectorAll("input[type=search]")).toHaveLength(1);
  });

  it("opens a panel with the box and one line on how it differs from the other box", async () => {
    await act(async () => toggle().click());
    expect(box()).not.toBeNull();
    expect(host.querySelector("label[for=jd]").textContent).toBe("Search the posting text");
    expect(host.querySelector(".adv-note").textContent).toMatch(/whole posting.*only the company and the title/);
  });

  it("sends the words with the request, says a filter is set, and names the words when nothing matched", async () => {
    await act(async () => toggle().click());
    await type("kubernetes terraform");
    expect(page.filters.text).toBe("kubernetes terraform");
    expect(asked.at(-1)).toBe("kubernetes terraform");
    expect(toggle().textContent).toBe("Advanced filters · 1");
    expect(toggle().className).toContain("on");
    expect(empty()).toBe(emptyMessage("kubernetes terraform"));
    expect(empty()).toContain("No posting contains all of those words");
  });

  it("still says a filter is set once the panel is closed", async () => {
    await act(async () => toggle().click());
    await type("rust");
    await act(async () => document.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape" })));
    expect(box()).toBeNull();
    expect(toggle().textContent).toBe("Advanced filters · 1");
  });

  it("Clear takes the filter off at once and the list comes back", async () => {
    await act(async () => toggle().click());
    await type("rust");
    const clear = [...host.querySelectorAll(".adv-pop button")].find((b) => b.textContent === "Clear");
    await act(async () => clear.click());
    await flush();
    expect(page.filters.text).toBe("");
    expect(box().value).toBe("");
    expect(toggle().textContent).toBe("Advanced filters");
    expect(asked.at(-1)).toBe("");
    expect(host.querySelectorAll(".row")).toHaveLength(1);
  });

  it("emptying the box by hand clears the filter too", async () => {
    await act(async () => toggle().click());
    await type("rust");
    await type("");
    expect(page.filters.text).toBe("");
    expect(toggle().textContent).toBe("Advanced filters");
  });

  it("empties itself when the page resets the filters", async () => {
    await act(async () => toggle().click());
    await type("rust");
    await act(async () => page.setFilters(FILTERS));
    await flush();
    expect(box().value).toBe("");
    expect(toggle().textContent).toBe("Advanced filters");
  });
});

describe("the empty list's message", () => {
  it("without posting words, points at the time window and the skill filter as before", () => {
    expect(emptyMessage("")).toBe("No jobs match. Widen the time window or clear the skill filter.");
    expect(emptyMessage("   ")).toBe("No jobs match. Widen the time window or clear the skill filter.");
  });
  it("one word: says no posting contains that word", () => {
    expect(emptyMessage(" rust ")).toBe("No posting contains that word. Every word you type has to appear somewhere in the posting.");
  });
  it("several words: says no posting contains all of them", () => {
    expect(emptyMessage("rust  go")).toMatch(/^No posting contains all of those words\./);
  });
});
