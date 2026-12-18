// @vitest-environment jsdom
// HIR-670: reading a CV fills the languages and the degree as well as the skills. Each of
// the two carries a "from CV" mark until the visitor changes it, and the line in the CV
// box counts what was found. The file reading itself is mocked: the text is what matters
// here, and cvProfile.test.js covers the reading rules. Since HIR-669 the drawer's
// languages are a list of removable names and "Show my jobs" saves (it needs a level).
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { act } from "react";
import { createRoot } from "react-dom/client";

vi.mock("./api.js", () => ({ api: { skills: () => new Promise(() => {}), skillsTogether: () => new Promise(() => {}) }, withRetry: (fn) => fn() }));
let cvText = "";
vi.mock("./cvText.js", () => ({ CvReadError: class extends Error {}, readCvFile: async () => cvText }));
const { default: ProfileDrawer } = await import("./ProfileDrawer.jsx");

globalThis.IS_REACT_ACT_ENVIRONMENT = true;

const taxonomyList = [{ id: "python", display: "Python" }, { id: "aws", display: "AWS" }];
const profile = { role: "AI engineer", seniority: [], languages: ["English"], degree: "", degree_field: "", production: false, skills: [] };

let box, root;
beforeEach(() => { box = document.createElement("div"); document.body.append(box); root = createRoot(box); });
afterEach(() => { act(() => root.unmount()); box.remove(); });

// The fields whose heading carries the "from CV" mark, by heading id.
const marks = () => [...box.querySelectorAll(".cvmark")].map((m) => m.closest(".label").id);
const status = () => box.querySelector('[role="status"]')?.textContent;
const languages = () => [...box.querySelectorAll(".chip.lang")].map((c) => c.firstChild.textContent);
const button = (text) => [...box.querySelectorAll("button")].find((b) => b.textContent === text);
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

    await readCv("Skills: Python, AWS\nEducation\nB.A. in Journalism, 2009\nLanguages\nEnglish (native), German (B1), Spanish (B2)");
    expect(status()).toMatch(/^CV read · 2 skills, 3 languages, a Bachelor's\. Check them below\./);
    expect(languages()).toEqual(["English", "German", "Spanish"]);
    expect(box.querySelector("#deg").value).toBe("bachelor");
    expect(box.querySelector("#dfield").value).toBe("Journalism");
    expect(marks()).toEqual(["lang-label", "deg-label"]);

    act(() => box.querySelector('[aria-label="Remove Spanish"]').click());
    expect(marks()).toEqual(["deg-label"]);
    type("dfield", "Media");
    expect(marks()).toEqual([]);

    act(() => button("Mid").click());
    act(() => button("Show my jobs").click());
    expect(save).toHaveBeenCalledWith({ ...profile, seniority: ["mid"], skills: ["aws", "python"], languages: ["English", "German"],
      degree: "bachelor", degree_field: "Media" });
  });

  it("fills nothing for languages or degree, and claims none, when the CV names neither", async () => {
    act(() => root.render(<ProfileDrawer onClose={() => {}} profile={profile} save={() => {}} taxonomyList={taxonomyList} />));
    await readCv("Built pipelines in Python for a German bank. Programming languages: Python, Go.");
    expect(status()).toMatch(/^CV read · 1 skill\. /);
    expect(languages()).toEqual(["English"]);
    expect(box.querySelector("#deg").value).toBe("none");   // a saved profile with no degree: "None / bootcamp"
    expect(marks()).toEqual([]);
  });

  // HIR-1024: a CV that says the work ran in production answers yes; one the visitor already
  // answered keeps its answer, and a CV that says nothing leaves "Choose".
  it("answers \"Shipped to production?\" from the CV only while it is unanswered", async () => {
    const cvSaysYes = "Jane Doe\nData Scientist / ML Engineer\nSUMMARY\nOne model runs in production for 40 analysts.";
    act(() => root.render(<ProfileDrawer onClose={() => {}} profile={null} save={() => {}} taxonomyList={taxonomyList} />));
    expect(box.querySelector("#prod").value).toBe("");
    await readCv("Python, SQL.");
    expect(box.querySelector("#prod").value).toBe("");
    await readCv(cvSaysYes);
    expect(box.querySelector("#prod").value).toBe("yes");
    expect(box.querySelector("#role").value).toBe("Data scientist");

    act(() => root.render(<ProfileDrawer key="again" onClose={() => {}} profile={null} save={() => {}} taxonomyList={taxonomyList} />));
    type("prod", "no");
    await readCv(cvSaysYes);
    expect(box.querySelector("#prod").value).toBe("no");
  });
});
