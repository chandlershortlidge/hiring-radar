// @vitest-environment jsdom
// HIR-854: reading a CV takes a few seconds, and the visitor can keep filling the form
// while "Reading…" shows. When the reading finishes, its results must be added to the
// profile as it stands then, not as it stood when the file was picked: a level, a role or
// a skill picked in the meantime stays. The file reading is held open by the test.
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { act } from "react";
import { createRoot } from "react-dom/client";

vi.mock("./api.js", () => ({ api: { skills: () => new Promise(() => {}), skillsTogether: () => new Promise(() => {}) }, withRetry: (fn) => fn() }));
let finish;
vi.mock("./cvText.js", () => ({ CvReadError: class extends Error {}, readCvFile: () => new Promise((resolve) => { finish = resolve; }) }));
const { default: ProfileDrawer } = await import("./ProfileDrawer.jsx");

globalThis.IS_REACT_ACT_ENVIRONMENT = true;

const taxonomyList = [{ id: "python", display: "Python" }, { id: "aws", display: "AWS" }];
const profile = { role: "AI engineer", seniority: [], languages: ["English"], degree: "", degree_field: "", production: false, skills: [] };

let box, root;
beforeEach(() => { box = document.createElement("div"); document.body.append(box); root = createRoot(box); });
afterEach(() => { act(() => root.unmount()); box.remove(); });

const button = (text) => [...box.querySelectorAll("button")].find((b) => b.textContent === text);
const pressed = (text) => button(text).getAttribute("aria-pressed") === "true" || button(text).classList.contains("on");

describe("choices made while a CV is being read", () => {
  it("keeps a level picked during the reading, and adds the CV's skills on top", async () => {
    const save = vi.fn();
    act(() => root.render(<ProfileDrawer onClose={() => {}} profile={profile} save={save} taxonomyList={taxonomyList} />));
    const input = box.querySelector('input[type="file"]');
    Object.defineProperty(input, "files", { value: [new File(["x"], "cv.txt")], configurable: true });
    await act(async () => { input.dispatchEvent(new Event("change", { bubbles: true })); });

    act(() => button("Senior").click());
    expect(pressed("Senior")).toBe(true);

    await act(async () => { finish("Skills: Python, AWS"); });
    expect(pressed("Senior")).toBe(true);

    act(() => button("Show my jobs").click());
    expect(save).toHaveBeenCalledWith({ ...profile, seniority: ["senior"], skills: ["aws", "python"] });
  });

  // HIR-1115: "No" picked while the CV is read stays No, though the CV says it shipped.
  it("keeps a production answer picked during the reading", async () => {
    act(() => root.render(<ProfileDrawer onClose={() => {}} profile={null} save={() => {}} taxonomyList={taxonomyList} />));
    const input = box.querySelector('input[type="file"]');
    Object.defineProperty(input, "files", { value: [new File(["x"], "cv.txt")], configurable: true });
    await act(async () => { input.dispatchEvent(new Event("change", { bubbles: true })); });

    const prod = box.querySelector("#prod");
    act(() => {
      Object.getOwnPropertyDescriptor(HTMLSelectElement.prototype, "value").set.call(prod, "no");
      prod.dispatchEvent(new Event("change", { bubbles: true }));
    });
    await act(async () => { finish("- Deployed the churn model to production"); });
    expect(box.querySelector("#prod").value).toBe("no");
  });
});
