// @vitest-environment jsdom
// HIR-670: reading a CV fills the languages and the degree as well as the skills. Each of
// the two carries a "from CV" mark until the visitor changes it, and the line under the
// CV button counts what was found. The file reading itself is mocked: the text is what
// matters here, and cvProfile.test.js covers the reading rules.
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { act } from "react";
import { createRoot } from "react-dom/client";

vi.mock("./api.js", () => ({ api: { skills: () => new Promise(() => {}) }, withRetry: (fn) => fn() }));
let cvText = "";
vi.mock("./cvText.js", () => ({ CvReadError: class extends Error {}, readCvFile: async () => cvText }));
const { default: ProfileDrawer } = await import("./ProfileDrawer.jsx");

globalThis.IS_REACT_ACT_ENVIRONMENT = true;

const taxonomyList = [{ id: "python", display: "Python" }, { id: "aws", display: "AWS" }];
const profile = { role: "AI engineer", seniority: [], languages: ["English"], degree: "", degree_field: "", production: false, skills: [] };

let box, root;
beforeEach(() => { box = document.createElement("div"); document.body.append(box); root = createRoot(box); });
afterEach(() => { act(() => root.unmount()); box.remove(); });

const marks = () => [...box.querySelectorAll(".cvmark")].map((m) => m.closest("label").htmlFor);
const status = () => box.querySelector('[role="status"]')?.textContent;
async function readCv(text) {
  cvText = text;
  const input = box.querySelector('input[type="file"]');
  Object.defineProperty(input, "files", { value: [new File(["x"], "cv.txt")], configurable: true });
  await act(async () => { input.dispatchEvent(new Event("change", { bubbles: true })); });
}
function type(id, value) {
  const el = box.querySelector(`#${id}`);
  const proto = el.tagName === "SELECT" ? HTMLSelectElement.prototype : HTMLInputElement.prototype;
  const setter = Object.getOwnPropertyDescriptor(proto, "value").set;
  act(() => { setter.call(el, value); el.dispatchEvent(new Event(el.tagName === "SELECT" ? "change" : "input", { bubbles: true })); });
}

describe("reading a CV in the profile drawer", () => {
  it("fills languages and degree, marks them, and counts what it found", async () => {
    const save = vi.fn();
    act(() => root.render(<ProfileDrawer onClose={() => {}} profile={profile} save={save} taxonomyList={taxonomyList} />));
    expect(marks()).toEqual([]);

    await readCv("Skills: Python, AWS\nEducation\nB.A. in Journalism, 2009\nLanguages\nEnglish (native), German (B1), Spanish (A2)");
    expect(status()).toMatch(/^CV read · 2 skills, 3 languages, a Bachelor's\./);
    expect(box.querySelector("#langs").value).toBe("English, German, Spanish");
    expect(box.querySelector("#deg").value).toBe("bachelor");
    expect(box.querySelector("#dfield").value).toBe("Journalism");
    expect(marks()).toEqual(["deg", "langs"]);

    type("langs", "English, German");
    expect(marks()).toEqual(["deg"]);
    type("dfield", "Media");
    expect(marks()).toEqual([]);

    act(() => [...box.querySelectorAll("button")].find((b) => b.textContent === "Save").click());
    expect(save).toHaveBeenCalledWith({ ...profile, skills: ["aws", "python"], languages: ["English", "German"], degree: "bachelor", degree_field: "Media" });
  });

  it("fills nothing for languages or degree, and claims none, when the CV names neither", async () => {
    act(() => root.render(<ProfileDrawer onClose={() => {}} profile={profile} save={() => {}} taxonomyList={taxonomyList} />));
    await readCv("Built pipelines in Python for a German bank. Programming languages: Python, Go.");
    expect(status()).toMatch(/^CV read · 1 skill\. /);
    expect(box.querySelector("#langs").value).toBe("English");
    expect(box.querySelector("#deg").value).toBe("");
    expect(marks()).toEqual([]);
  });
});
