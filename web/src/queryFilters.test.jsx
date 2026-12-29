// @vitest-environment jsdom
// HIR-671 (spec §7): the query row's filters. They start from the profile, apply at once,
// show how many jobs each option keeps, and hold the posting-text search that used to sit
// behind the job list's "Advanced filters" button (HIR-189), which is gone.
import { afterEach, beforeEach, describe, expect, it } from "vitest";
import { act, useState } from "react";
import { createRoot } from "react-dom/client";
import QueryFilters, { JobCount } from "./QueryFilters.jsx";
import { emptyHints, emptyMessage } from "./JobList.jsx";
import { profileFilters } from "./visitFilters.js";
import { EMPTY } from "./profile.js";

globalThis.IS_REACT_ACT_ENVIRONMENT = true;

const DEFAULT = { cities: ["Berlin"], compare: false, seniorities: [], families: [], requirement: "required", window: "open",
  german: "any", degree: "any", production: "any", skillIds: [], query: "", text: "" };
const WINDOWS = { open: "Currently open", "30d": "Last 30 days", "90d": "Last 90 days", all: "All" };
const COUNTS = { total: 98, all: 143, options: {
  seniorities: { intern: 10, junior: 20, mid: 50, senior: 40, unstated: 33 }, german: { any: 143, not_required: 120 },
  degree: { any: 143, none: 90, open: 100, required: 43 }, production: { any: 143, none: 100, not_required: 110, required: 33 },
  window: { open: 143, "30d": 150, "90d": 200, all: 400 } } };
const juniorMid = { ...EMPTY, role: "AI engineer", seniority: ["junior", "mid"], languages: ["English"] };

let host, root, page;
function Page({ profile }) {
  const [filters, setFilters] = useState(() => ({ ...DEFAULT, ...profileFilters(profile, DEFAULT) }));
  page = { filters };
  const set = (patch) => setFilters((f) => ({ ...f, ...patch }));
  return <QueryFilters filters={filters} set={set} defaults={DEFAULT} windows={WINDOWS} profile={profile} counts={COUNTS} />;
}
const draw = (profile) => act(async () => root.render(<Page profile={profile} />));
const chip = (name) => host.querySelector(`.qchip[aria-label^="${name}:"]`);
const open = (name) => act(async () => chip(name).click());
const option = (words) => [...host.querySelectorAll(".qopt")].find((b) => b.querySelector(".t").textContent === words);
const wait = (ms) => act(async () => { await new Promise((r) => setTimeout(r, ms)); });

beforeEach(() => { host = document.createElement("div"); document.body.append(host); root = createRoot(host); });
afterEach(() => { act(() => root.unmount()); host.remove(); });

describe("the chips, set from a Junior + Mid, English-only profile", () => {
  beforeEach(() => draw(juniorMid));

  it("read the profile's seniority as filled plum and leave Language plain on Any language (HIR-1143)", () => {
    expect(chip("Seniority").textContent).toBe("Junior + Mid▾");
    expect(chip("Seniority").className).toBe("qchip mine");
    expect(chip("Language").textContent).toBe("Any language▾");
    expect(chip("Language").className).toBe("qchip");
    expect(chip("More filters").textContent).toBe("More▾");
    expect(chip("More filters").className).toBe("qchip");
  });

  it("keep German-required jobs shown by default and keep jobs that name no level", () => {
    expect(page.filters.german).toBe("any");
    expect(page.filters.seniorities).toEqual(["junior", "mid", "unstated"]);
    expect(page.filters.degree).toBe("any");
    expect(page.filters.production).toBe("any");
  });

  it("show how many jobs each option keeps, and apply a pick at once", async () => {
    await open("Seniority");
    expect([...host.querySelectorAll(".qopt .t")].map((t) => t.textContent)).toEqual(["Intern", "Junior", "Mid", "Senior", "Not stated"]);
    expect(option("Intern").querySelector(".n").textContent).toBe("10");
    expect(option("Senior").querySelector(".n").textContent).toBe("40");
    expect(option("Not stated").getAttribute("aria-pressed")).toBe("true");
    await act(async () => option("Junior").click());
    expect(page.filters.seniorities).toEqual(["mid", "unstated"]);
    expect(chip("Seniority").textContent).toBe("Mid▾");
    expect(chip("Seniority").className).toBe("qchip on");   // changed this visit: outlined
    // every option on is every job: "Any level", filtering nothing
    await act(async () => option("Intern").click());
    await act(async () => option("Junior").click());
    await act(async () => option("Senior").click());
    expect(page.filters.seniorities).toEqual([]);
    expect(chip("Seniority").textContent).toBe("Any level▾");
  });

  it("say the change leaves the profile alone and switch Language back to Any language on Reset", async () => {
    await open("Language");
    expect([...host.querySelectorAll(".qopt .t")].map((t) => t.textContent)).toEqual(["Any language", "No German required"]);
    await act(async () => option("No German required").click());
    expect(page.filters.german).toBe("not_required");
    expect(chip("Language").textContent).toBe("No German required▾");
    expect(chip("Language").className).toBe("qchip on");
    const foot = host.querySelector(".qmenu-note");
    expect(foot.textContent).toBe("Not saved to your profile · Reset to my profile");
    await act(async () => foot.querySelector("button").click());
    expect(page.filters.german).toBe("any");
    expect(chip("Language").textContent).toBe("Any language▾");
    expect(chip("Language").className).toBe("qchip");
  });

  // HIR-1163: Reset a moment after typing a word left the box's text as it was ("" before
  // and after), so the box was not emptied and wrote the waiting word a moment later.
  it("Reset clears a word still waiting to be applied", async () => {
    await open("More filters");
    await act(async () => option("Degree required").click());
    await act(async () => {
      const input = host.querySelector("#jd");
      Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value").set.call(input, "kube");
      input.dispatchEvent(new Event("input", { bubbles: true }));
    });
    await wait(80);
    await act(async () => host.querySelector(".qmenu-note button").click());
    expect(page.filters.degree).toBe("any");
    await wait(350);
    expect(page.filters.text).toBe("");
    expect(host.querySelector("#jd").value).toBe("");
  });

  it("holds degree, production experience, time window and the posting text in More", async () => {
    await open("More filters");
    expect([...host.querySelectorAll(".qmore legend")].map((l) => l.textContent))
      .toEqual(["Degree", "Production experience", "Time window"]);
    expect(option("Last 90 days").querySelector(".n").textContent).toBe("200");
    await act(async () => option("Degree required").click());
    expect(page.filters.degree).toBe("required");
    expect(chip("More filters").textContent).toBe("More · 1▾");
  });

  // HIR-833 / HIR-1294: "Not required" holds "Not mentioned at all"; the explanation sits
  // in an accessible info tooltip beside the fieldset legend instead of an inline note wall.
  it("names the production options apart and says that Not required holds Not mentioned at all", async () => {
    await open("More filters");
    const box = [...host.querySelectorAll(".qmore fieldset")].find((f) => f.querySelector("legend").textContent === "Production experience");
    expect([...box.querySelectorAll(".qopt .t")].map((t) => t.textContent)).toEqual(["Any", "Not required", "Not mentioned at all", "Required"]);
    const tip = box.querySelector(".info-tip").getAttribute("aria-label");
    expect(tip).toContain("“Not required” includes");
    expect(tip).toContain("“Not mentioned at all”");
  });

  // HIR-875 / HIR-1294: "Open without one" holds "Not mentioned" too; explained in its tooltip.
  it("says under the degree options that Open without one holds Not mentioned", async () => {
    await open("More filters");
    const box = [...host.querySelectorAll(".qmore fieldset")].find((f) => f.querySelector("legend").textContent === "Degree");
    expect([...box.querySelectorAll(".qopt .t")].map((t) => t.textContent)).toEqual(["Any", "Open without one", "Not mentioned", "Degree required"]);
    const tip = box.querySelector(".info-tip").getAttribute("aria-label");
    expect(tip).toContain("“Open without one” includes");
    expect(tip).toContain("“Not mentioned”");
  });
});

describe("the posting-text search, now in More", () => {
  const type = async (value) => {
    const input = host.querySelector("#jd");
    const setter = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value").set;
    await act(async () => { setter.call(input, value); input.dispatchEvent(new Event("input", { bubbles: true })); });
    await wait(300);   // past the quarter-second the box waits after the last key
  };

  it("sends the words a moment after the last key, counts as a More filter, and clears", async () => {
    await draw(null);
    await open("More filters");
    await type("kubernetes terraform");
    expect(page.filters.text).toBe("kubernetes terraform");
    expect(chip("More filters").textContent).toBe("More · 1▾");
    await type("");
    expect(page.filters.text).toBe("");
    expect(chip("More filters").textContent).toBe("More▾");
  });

  // HIR-857: closing the menu inside the quarter-second used to drop what was typed.
  const typeOnly = (value) => act(async () => {
    const input = host.querySelector("#jd");
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value").set.call(input, value);
    input.dispatchEvent(new Event("input", { bubbles: true }));
  });
  const escape = () => act(async () => document.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape" })));
  const clickAway = () => act(async () => document.body.dispatchEvent(new MouseEvent("mousedown", { bubbles: true })));

  it.each([["Escape", escape], ["a click elsewhere", clickAway]])(
    "keeps words typed just before the menu closes by %s, and shows them on reopening", async (_, close) => {
      await draw(null);
      await open("More filters");
      await typeOnly("kubernetes");
      await wait(100);
      await close();
      expect(host.querySelector("#jd")).toBeNull();
      expect(page.filters.text).toBe("kubernetes");
      expect(chip("More filters").textContent).toBe("More · 1▾");
      await open("More filters");
      expect(host.querySelector("#jd").value).toBe("kubernetes");
    });

  it("does not send the words twice when the menu closes after they were applied", async () => {
    let sends = 0;
    function Counting() {
      const [filters, setFilters] = useState(DEFAULT);
      page = { filters };
      const set = (patch) => { if ("text" in patch) sends += 1; setFilters((f) => ({ ...f, ...patch })); };
      return <QueryFilters filters={filters} set={set} defaults={DEFAULT} windows={WINDOWS} profile={null} counts={COUNTS} />;
    }
    await act(async () => root.render(<Counting />));
    await open("More filters");
    await type("kubernetes");
    await escape();
    expect(page.filters.text).toBe("kubernetes");
    expect(sends).toBe(1);
  });
});

describe("without a profile", () => {
  it("the chips read Any level, Any language, More and filter nothing", async () => {
    await draw(null);
    expect(chip("Seniority").textContent).toBe("Any level▾");
    expect(chip("Language").textContent).toBe("Any language▾");
    expect(chip("Seniority").className).toBe("qchip");
    expect(page.filters.german).toBe("any");
    await open("Seniority");
    expect(host.querySelector(".qmenu-note").textContent).toBe("Not saved to your profile");
  });
});

describe("the count at the right of the row", () => {
  const show = (props) => act(async () => root.render(<JobCount counts={COUNTS} onShowAll={() => {}} onAddProfile={() => {}} {...props} />));

  it("reads 'N of M jobs · show all' when filtered", async () => {
    await show({ filtered: true, profile: juniorMid });
    expect(host.textContent).toBe("98 of 143 jobs · show all");
  });

  it("asks for a profile when there is none and nothing is filtered", async () => {
    await show({ filtered: false, profile: null });
    expect(host.textContent).toBe("143 jobs · Add your profile to see only jobs that fit");
  });

  it("reserves space with a skeleton placeholder while counts are loading (HIR-1294)", async () => {
    await show({ counts: null, filtered: false, profile: null });
    expect(host.querySelector(".qcount .skel")).not.toBeNull();
    expect(host.textContent).toBe("");
  });

  it("reads 'N jobs · show open' when a widened time window exceeds the open baseline (HIR-1316)", async () => {
    await show({ counts: { ...COUNTS, total: 400, all: 143 }, filtered: true, profile: null });
    expect(host.textContent).toBe("400 jobs · show open");
  });
});

describe("the empty list's message", () => {
  it("offers the time window whenever it can still be widened, since its control is in the query row on every list page (HIR-664)", () => {
    expect(emptyHints({ window: "open", skillIds: [], query: "" }).window).toBe(true);
    expect(emptyHints({ window: "30d", skillIds: [], query: "" }).window).toBe(true);
    expect(emptyHints({ window: "all", skillIds: [], query: "" }).window).toBe(false);
    expect(emptyMessage("", emptyHints({ window: "open", skillIds: ["python"], query: "" }, 1)))
      .toBe("No jobs match. Clear the skill filter, remove a filter chip or widen the time window.");
  });
  it("without posting words, names only the filters actually on (HIR-664)", () => {
    expect(emptyMessage("")).toBe("No jobs match.");
    expect(emptyMessage("   ")).toBe("No jobs match.");
    expect(emptyMessage("", { window: true, skills: true })).toBe("No jobs match. Clear the skill filter or widen the time window.");
    expect(emptyMessage("", { query: "tesla", others: true })).toBe("No jobs match. Change the company-or-title search or remove a filter chip.");
  });
  it("one word: says no posting contains that word", () => {
    expect(emptyMessage(" rust ")).toBe("No posting contains that word. Every word you type has to appear somewhere in the posting.");
  });
  it("several words: says no posting contains all of them", () => {
    expect(emptyMessage("rust  go")).toMatch(/^No posting contains all of those words\./);
  });
  // HIR-1060: "&" is ignored by the search, so the empty list must not blame it.
  it("only symbols typed: the ordinary message, not one blaming the word", () => {
    expect(emptyMessage("&")).toBe("No jobs match.");
    expect(emptyMessage(" & / ", { skills: true })).toBe("No jobs match. Clear the skill filter.");
  });
  it("counts only the words the search used", () => {
    expect(emptyMessage("RAG &")).toMatch(/^No posting contains that word\./);
  });
});

// HIR-797: on a phone the level menu stayed open over the header after a pick, no menu had
// a close button, and a tap outside the More menu also landed on the chart behind it.
describe("on a phone", () => {
  const realMatch = window.matchMedia;
  const phone = (hoverNone) => {
    window.matchMedia = (q) => ({ matches: hoverNone && q === "(hover: none)", media: q, addEventListener() {}, removeEventListener() {} });
  };
  afterEach(() => { window.matchMedia = realMatch; });
  const pop = () => host.querySelector(".qmenu-pop");

  it("closes the level menu after a pick, with the pick applied", async () => {
    phone(true);
    await draw(null);
    await open("Seniority");
    await act(async () => option("Junior").click());
    expect(page.filters.seniorities).toEqual(["junior"]);
    expect(pop()).toBeNull();
  });

  it("closes the language menu after a pick", async () => {
    phone(true);
    await draw(juniorMid);
    await open("Language");
    await act(async () => option("No German required").click());
    expect(page.filters.german).toBe("not_required");
    expect(pop()).toBeNull();
  });

  // HIR-1051: the pick closed the menu and focus fell to the page's start.
  it("hands focus back to the menu's chip when a pick closes it", async () => {
    phone(true);
    await draw(null);
    await open("Seniority");
    const junior = option("Junior");
    junior.focus();
    await act(async () => junior.click());
    expect(pop()).toBeNull();
    expect(document.activeElement).toBe(chip("Seniority"));
  });

  it("keeps More open after a pick, since it holds several filters", async () => {
    phone(true);
    await draw(null);
    await open("More filters");
    await act(async () => option("Last 30 days").click());
    expect(page.filters.window).toBe("30d");
    expect(pop()).not.toBeNull();
  });

  it("keeps the level menu open after a pick on a screen that can hover, so two levels can be picked", async () => {
    phone(false);
    await draw(null);
    await open("Seniority");
    await act(async () => option("Junior").click());
    await act(async () => option("Mid").click());
    expect(page.filters.seniorities).toEqual(["junior", "mid"]);
    expect(pop()).not.toBeNull();
  });

  it("gives every menu a Done button that closes it", async () => {
    await draw(juniorMid);
    for (const name of ["Seniority", "Language", "More filters"]) {
      await open(name);
      const done = [...pop().querySelectorAll("button")].find((b) => b.textContent === "Done");
      expect(done).toBeTruthy();
      await act(async () => done.click());
      expect(pop()).toBeNull();
      expect(chip(name).getAttribute("aria-expanded")).toBe("false");
    }
  });

  it("closes More on a tap outside it, and that tap reaches nothing behind", async () => {
    phone(true);
    await draw(null);
    let behind = 0;
    const chart = document.createElement("button");
    chart.addEventListener("click", () => { behind += 1; });
    document.body.append(chart);
    await open("More filters");
    const before = { ...page.filters };
    const back = host.querySelector(".qmenu-back");
    expect(back).not.toBeNull();
    // the layer under the menu is what a tap outside lands on
    await act(async () => {
      back.dispatchEvent(new MouseEvent("mousedown", { bubbles: true }));
      back.dispatchEvent(new MouseEvent("click", { bubbles: true, cancelable: true }));
    });
    expect(pop()).toBeNull();
    expect(host.querySelector(".qmenu-back")).toBeNull();
    expect(page.filters).toEqual(before);
    expect(behind).toBe(0);
    chart.remove();
  });
});
