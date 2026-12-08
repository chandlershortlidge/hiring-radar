// @vitest-environment jsdom
// HIR-616: the robot visitor's profile step clicks the drawer's first skill chip and expects
// match pills on the list. The chips draw at once in the skill list's own order and are
// reordered by how often the market asks for each skill when those counts arrive; only
// then does a chip show its count. The visitor waits for that count before clicking, so
// this pins the signal it waits on: no count before the market's answer, and after it the
// first chip is the most-asked-for skill, with its count.
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { act } from "react";
import { createRoot } from "react-dom/client";

let answer;
vi.mock("./api.js", () => ({ api: { skills: () => new Promise((resolve) => { answer = resolve; }) }, withRetry: (fn) => fn() }));
const { default: ProfileDrawer } = await import("./ProfileDrawer.jsx");

globalThis.IS_REACT_ACT_ENVIRONMENT = true;

// The skill list's own order puts a rare skill first; the market asks for Python most.
const taxonomyList = [{ id: "airflow", display: "Airflow" }, { id: "python", display: "Python" }];

let box, root;
beforeEach(() => { box = document.createElement("div"); document.body.append(box); root = createRoot(box); });
afterEach(() => { act(() => root.unmount()); box.remove(); });
const firstChip = () => box.querySelector(".pchips .pchip");

describe("the profile drawer's skill chips", () => {
  it("show no count until the market's counts arrive, then lead with the most-asked-for skill", async () => {
    act(() => root.render(<ProfileDrawer onClose={() => {}} profile={null} save={() => {}} taxonomyList={taxonomyList} />));
    expect(firstChip().textContent).toBe("Airflow");
    expect(firstChip().querySelector("small")).toBeNull();

    await act(async () => answer({ skills: [{ skill_id: "python", display: "Python", count: 120 }] }));
    expect(firstChip().firstChild.textContent).toBe("Python");
    expect(firstChip().querySelector("small").textContent).toBe("120");
  });
});

// HIR-694: the job list's "Upload your CV" card opens the drawer at its CV upload: the
// "Fill from your CV" button has the focus, so the next tap or Enter picks the file.
describe("the profile drawer opened from the CV card", () => {
  const cvButton = () => [...box.querySelectorAll("button")].find((b) => b.textContent === "Fill from your CV");
  it("focuses Fill from your CV", () => {
    act(() => root.render(<ProfileDrawer onClose={() => {}} profile={null} save={() => {}} taxonomyList={taxonomyList} startAtCv />));
    expect(document.activeElement).toBe(cvButton());
  });

  it("leaves the focus alone when opened any other way", () => {
    act(() => root.render(<ProfileDrawer onClose={() => {}} profile={null} save={() => {}} taxonomyList={taxonomyList} />));
    expect(document.activeElement).not.toBe(cvButton());
  });
});

// HIR-668: until Profile 2/6 rebuilds the drawer, its controls write the new shape: any
// number of levels, a typed list of languages, and a field next to the degree.
describe("the profile drawer's stop-gap controls", () => {
  const button = (text) => [...box.querySelectorAll(".levels button")].find((b) => b.textContent === text);
  const type = (id, value) => {
    const el = box.querySelector(`#${id}`);
    const setter = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value").set;
    act(() => { setter.call(el, value); el.dispatchEvent(new Event("input", { bubbles: true })); });
  };

  it("save several levels, the languages typed and the degree's field", () => {
    const save = vi.fn();
    const profile = { role: "AI engineer", seniority: ["mid"], languages: ["English"], degree: "bachelor", degree_field: "",
      production: false, skills: [] };
    act(() => root.render(<ProfileDrawer onClose={() => {}} profile={profile} save={save} taxonomyList={taxonomyList} />));
    expect(button("Mid").getAttribute("aria-pressed")).toBe("true");
    act(() => button("Junior").click());
    type("langs", "English, german, English, ");
    type("dfield", "Journalism");
    act(() => [...box.querySelectorAll("button")].find((b) => b.textContent === "Save").click());
    expect(save).toHaveBeenCalledWith({ ...profile, seniority: ["junior", "mid"], languages: ["English", "german"], degree_field: "Journalism" });
    expect(box.querySelector("#prod").textContent).not.toMatch(/not yet/i);
  });

  it("keep the first chip in the skill rows a skill, as the site watch expects", () => {
    act(() => root.render(<ProfileDrawer onClose={() => {}} profile={null} save={() => {}} taxonomyList={taxonomyList} />));
    expect(firstChip().textContent).toBe("Airflow");
  });
});

describe("the languages box", () => {
  it("splits on commas, trims, and drops blanks and repeats", async () => {
    const { parseLanguages } = await import("./ProfileDrawer.jsx");
    expect(parseLanguages(" English,German ,, english, Spanish,")).toEqual(["English", "German", "Spanish"]);
    expect(parseLanguages("")).toEqual([]);
  });
});
