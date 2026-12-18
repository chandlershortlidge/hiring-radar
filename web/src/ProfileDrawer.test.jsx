// @vitest-environment jsdom
// HIR-669: the profile drawer as spec §7a draws it, in Chandler's wording of 7 Dec. Top to
// bottom: "Upload your CV", "or add manually", six numbered fields, and "Show my jobs",
// which stays inactive until a role and a level are picked. Driven the way a visitor
// clicks, against a stand-in server for the market's skill counts and a stand-in file
// reader for the CV (the matching itself is the real one).
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { act } from "react";
import { createRoot } from "react-dom/client";
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { contrast, look, paint, rootVars } from "./cssLooks.testutil.js";

let answer;
vi.mock("./api.js", () => ({ api: { skills: () => new Promise((resolve) => { answer = resolve; }), skillsTogether: () => new Promise(() => {}) }, withRetry: (fn) => fn() }));
let cvText = "";
vi.mock("./cvText.js", () => ({ CvReadError: class extends Error {}, readCvFile: () => Promise.resolve(cvText) }));
const { default: ProfileDrawer, parseLanguages, cvLine, savedWhere } = await import("./ProfileDrawer.jsx");
const { speaksGerman } = await import("./profile.js");
const { findLanguages } = await import("./cvProfile.js");

globalThis.IS_REACT_ACT_ENVIRONMENT = true;

// The skill list's own order puts a rare skill first; the market asks for Python most.
const taxonomyList = [{ id: "airflow", display: "Airflow" }, { id: "python", display: "Python" }, { id: "sql", display: "SQL" }];
const SAVED = { role: "AI engineer", seniority: ["mid"], languages: ["English"], degree: "bachelor", degree_field: "",
  production: false, skills: [] };

let box, root;
beforeEach(() => { box = document.createElement("div"); document.body.append(box); root = createRoot(box); });
afterEach(() => { act(() => root.unmount()); box.remove(); });

const open = (props = {}) => act(() => root.render(
  <ProfileDrawer onClose={() => {}} profile={null} save={() => {}} taxonomyList={taxonomyList} {...props} />));
const button = (text) => [...box.querySelectorAll("button")].find((b) => b.textContent === text);
const click = (el) => act(() => el.click());
const choose = (id, value) => act(() => {
  const el = box.querySelector(`#${id}`);
  el.value = value;
  el.dispatchEvent(new Event("change", { bubbles: true }));
});
const type = (id, value) => act(() => {
  const el = box.querySelector(`#${id}`);
  Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value").set.call(el, value);
  el.dispatchEvent(new Event("input", { bubbles: true }));
});
const labels = () => [...box.querySelectorAll(".drawer-body .field > label, .drawer-body .field > .label")].map((l) => l.textContent);
const mine = () => [...box.querySelectorAll(".skillbox .chips.mine .chip.have")].map((c) => c.textContent);
const uploadCv = async (text) => {
  cvText = text;
  const input = box.querySelector('input[type="file"]');
  Object.defineProperty(input, "files", { value: [new File([text], "cv.txt")], configurable: true });
  await act(async () => { input.dispatchEvent(new Event("change", { bubbles: true })); });
};

// HIR-855: signed in, a saved profile also goes to the account, so the line under the title
// must not say it stays on this device. Signed out, the spec's line (§7a item 1).
describe("the line under the drawer's title says where the profile is kept", () => {
  const sub = () => box.querySelector(".drawer-head p").textContent;
  it("tells a signed-in visitor the profile is in their account", () => {
    open({ account: { enabled: true, user: { email: "a@b.c" } } });
    expect(sub()).toBe("Saved in this browser and in your account.");
    expect(sub()).not.toMatch(/only/);
  });
  it("says this browser only when the account refused the profile at sign-in (HIR-959)", () => {
    open({ account: { enabled: true, user: { email: "a@b.c" }, profileRefused: true } });
    expect(sub()).toBe("Saved in this browser.");
    expect(sub()).not.toMatch(/account/);
  });
  it("tells a signed-out visitor it is in this browser and that signing in keeps it everywhere", () => {
    open({ account: { enabled: true, user: null } });
    expect(sub()).toBe("Saved in this browser. Sign in to keep it on every device.");
  });
  it("says this browser only when accounts are off or not yet known", () => {
    expect(savedWhere({ enabled: false, user: null })).toBe("Saved in this browser.");
    expect(savedWhere(null)).toBe("Saved in this browser.");
  });
});

describe("the empty profile drawer", () => {
  it("opens on the CV upload, then 'or add manually' and the six fields in order, in Chandler's words", () => {
    open();
    expect(box.querySelector(".drawer-head p").textContent).toBe("Saved in this browser.");
    const body = box.querySelector(".drawer-body");
    expect(body.firstElementChild.className).toBe("cv-box");
    expect(body.firstElementChild.querySelector("button").textContent).toBe("Upload your CV");
    expect(body.firstElementChild.querySelector("p").textContent)
      .toBe("Automatically add your skills, languages, degree and experience. Saved in this browser only.");
    expect(body.children[1].textContent).toBe("or add manually");
    expect(labels()).toEqual(["1 · Target role", "2 · Seniority", "3 · Your skills", "4 · Languages", "5 · Degree",
      "6 · Shipped to production?"]);
    expect(box.querySelector("#role option:checked").textContent).toBe("Choose a role");
    expect(box.querySelector("#deg option:checked").textContent).toBe("Level");
    expect(box.querySelector("#dfield").placeholder).toBe("Field");
    expect(box.querySelector("#prod option:checked").textContent).toBe("Choose");
    expect(box.querySelector(".skillbox .placeholder").textContent).toBe("Python, SQL, etc.");
    expect(body.textContent).toContain("Any level you'd apply for.");
    expect(body.textContent).toContain("Filled: in your profile. Outlined: often asked in your role; tap to add.");
  });

  it("has no professional-German question and no single seniority dropdown", () => {
    open();
    expect(box.textContent).not.toMatch(/professional german/i);
    expect(box.querySelectorAll("select")).toHaveLength(3);   // role, degree level, production
    expect([...box.querySelectorAll(".levels .opt")].map((b) => b.textContent)).toEqual(["Junior", "Mid", "Senior"]);
  });
});

describe("Show my jobs", () => {
  it("is inactive until a role and at least one level are picked, then saves, shows the jobs and closes", () => {
    const save = vi.fn(), onShowJobs = vi.fn(), onClose = vi.fn();
    open({ save, onShowJobs, onClose });
    const show = () => button("Show my jobs");
    expect(show().disabled).toBe(true);
    expect(box.querySelector(".drawer-foot").textContent).toContain("Pick a role and seniority first");
    choose("role", "ML engineer");
    expect(show().disabled).toBe(true);
    click(button("Junior"));
    click(button("Mid"));
    expect(show().disabled).toBe(false);
    expect(box.querySelector(".drawer-foot").textContent).not.toContain("Pick a role and seniority first");
    click(show());
    expect(save).toHaveBeenCalledWith({ role: "ML engineer", seniority: ["junior", "mid"], languages: [], degree: "",
      degree_field: "", production: false, skills: [] });
    expect(onShowJobs).toHaveBeenCalledTimes(1);
    expect(onClose).toHaveBeenCalledTimes(1);
  });

  it("goes inactive again when the last level is taken off", () => {
    open({ profile: SAVED });
    expect(button("Show my jobs").disabled).toBe(false);
    click(button("Mid"));
    expect(button("Show my jobs").disabled).toBe(true);
  });

  // HIR-717: without a hover rule of its own the button took the general one, a pale fill
  // under its white text, and the label vanished. vitest cannot hover, so this reads the
  // stylesheet: since HIR-736 the button is a main button, and its hover is the main
  // button's, one plum step darker under the same white label "Upload your CV" keeps.
  it("darkens on hover and keeps its white label, rather than turning pale", () => {
    // a path, not import.meta.url: under jsdom that URL is not a file:// one
    const css = readFileSync(fileURLToPath(new URL("./styles.css", `file://${__filename}`)), "utf8");
    const vars = rootVars(css);
    const hover = paint(look(css, [".btn", ".btn.show-jobs"], ":hover"), vars);
    expect(hover).toMatchObject({ fill: vars["--action-hover"], text: vars["--text-inverse"] });
    expect(contrast(hover.text, hover.fill)).toBeGreaterThanOrEqual(4.5);
    expect(paint(look(css, [".btn", ".btn.show-jobs"]), vars).text).toBe(vars["--text-inverse"]);
    expect(hover).toEqual(paint(look(css, [".btn", ".btn.cv-up"], ":hover"), vars));
  });
});

describe("the skills box", () => {
  it("shows every skill in the profile as a filled chip, never 'and N more', then + Choose more", () => {
    const many = Array.from({ length: 45 }, (_, i) => ({ id: `s${i}`, display: `Skill ${i}` }));
    open({ profile: { ...SAVED, skills: many.map((s) => s.id) }, taxonomyList: many });
    expect(mine()).toHaveLength(45);
    expect(box.textContent).not.toMatch(/and \d+ more/i);
    const chips = box.querySelector(".skillbox .chips.mine");
    expect(chips.lastElementChild.textContent).toBe("+ Choose more");
    expect(labels()[2]).toBe("3 · Skills");
  });

  // HIR-616: the robot visitor waits for a count before it clicks the first search result,
  // so the counts are the signal it waits on: none before the market's answer, and after it
  // the first result is the most-asked-for skill, with its count.
  it("+ Choose more opens the search, led by the most-asked-for skill once the counts arrive", async () => {
    open();
    expect(box.querySelector(".skill-search")).toBeNull();
    click(button("+ Choose more"));
    const first = () => box.querySelector(".skill-search .chip");
    expect(first().textContent).toBe("+Airflow");
    expect(first().querySelector("small")).toBeNull();
    await act(async () => answer({ skills: [{ skill_id: "python", display: "Python", count: 120 }] }));
    expect(first().textContent).toBe("+Python120");
    expect(first().querySelector("small").textContent).toBe("120");
  });

  it("adds a found skill as a filled chip at the end, leaves it out of the search, and a tap takes it off", () => {
    open({ profile: { ...SAVED, skills: ["sql"] } });
    click(button("+ Choose more"));
    type("sq", "pyth");
    click(box.querySelector(".skill-search .chip"));
    expect(mine()).toEqual(["✓SQL", "✓Python"]);
    expect(box.querySelector(".skill-search").textContent).toContain("No skill matches");
    click(box.querySelectorAll(".skillbox .chip.have")[0]);
    expect(mine()).toEqual(["✓Python"]);
  });
});

describe("the drawer after a CV is read", () => {
  it("shrinks the CV box to one line, marks the CV's skills, and colours only role and seniority", async () => {
    open();
    await uploadCv("Built pipelines in Python and SQL for five years.");
    const cv = box.querySelector(".cv-box.done");
    expect(cv.textContent).toBe("CV read · 2 skills. Check them below. · Replace CV");
    expect(cv.querySelector("button").textContent).toBe("Replace CV");
    expect(labels()[2]).toBe("3 · Skills · 2 added from your CV");
    expect(mine()).toEqual(["✓Pythonfrom CV", "✓SQLfrom CV"]);
    const asked = [...box.querySelectorAll(".field.ask")];
    expect(asked.map((f) => f.querySelector("label, .label").textContent)).toEqual(["1 · Target role", "2 · Seniority"]);
    expect(asked[0].textContent).toContain("We couldn't figure it out. Please add it below.");
    choose("role", "AI engineer");
    click(button("Senior"));
    expect(box.querySelectorAll(".field.ask")).toHaveLength(0);
  });

  it("says so plainly when the CV names no skill", async () => {
    open();
    await uploadCv("Nothing here the skill list knows.");
    expect(box.querySelector(".cv-box.done").textContent).toBe("CV read · nothing in it we could match. Fill in your profile below. · Replace CV");
    expect(cvLine({ skills: 1, languages: 0, degree: "" })).toBe("1 skill. Check them below.");
    expect(cvLine({ skills: 14, languages: 3, degree: "bachelor" })).toBe("14 skills, 3 languages, a Bachelor's. Check them below.");
  });
});

// HIR-694: opened from an "Upload your CV" button elsewhere on the page, the drawer focuses
// its own, so the next tap or Enter picks the file.
describe("the profile drawer opened at the CV upload", () => {
  it("focuses Upload your CV", () => {
    open({ startAtCv: true });
    expect(document.activeElement).toBe(button("Upload your CV"));
  });

  it("leaves the focus alone when opened any other way", () => {
    open();
    expect(document.activeElement).not.toBe(button("Upload your CV"));
  });
});

describe("languages, degree and production", () => {
  it("adds languages by type-ahead or as typed, removes them, and saves the degree's level and field", () => {
    const save = vi.fn();
    open({ profile: SAVED, save });
    expect(box.querySelector("#deg option:checked").textContent).toBe("Bachelor's");
    expect(box.querySelector("#prod option:checked").textContent).toBe("No");
    click(button("+ Add a language"));
    type("lang", "ger");
    click(button("+German"));
    type("lang", "Klingon, english");
    act(() => box.querySelector("#lang").dispatchEvent(new KeyboardEvent("keydown", { key: "Enter", bubbles: true })));
    expect([...box.querySelectorAll(".chip.lang")].map((c) => c.firstChild.textContent)).toEqual(["English", "German", "Klingon"]);
    click(box.querySelector('[aria-label="Remove Klingon"]'));
    choose("deg", "master");
    type("dfield", "Journalism");
    choose("prod", "yes");
    click(button("Show my jobs"));
    expect(save).toHaveBeenCalledWith({ ...SAVED, languages: ["English", "German"], degree: "master",
      degree_field: "Journalism", production: true });
  });

  it("stores None / bootcamp as no degree", () => {
    const save = vi.fn();
    open({ profile: SAVED, save });
    choose("deg", "none");
    expect(box.querySelector("#deg option:checked").textContent).toBe("None / bootcamp");
    click(button("Show my jobs"));
    expect(save.mock.calls[0][0].degree).toBe("");
  });
});

describe("the languages box", () => {
  it("splits on commas, trims, and drops blanks and repeats", () => {
    expect(parseLanguages(" English,German ,, english, Spanish,")).toEqual(["English", "German", "Spanish"]);
    expect(parseLanguages("")).toEqual([]);
  });
});

// HIR-1063: what a visitor types under "+ Add a language", split as the drawer splits it,
// is read for German as a CV would be. A stated level of B1 or above, "fluent" or "not
// native" wins over a beginner or "no" word beside it; a beginner's level next to the name
// does not count, with or without a comma inside the bracket.
describe("typed German levels (HIR-1063)", () => {
  const SPEAKS = ["German (B2 – learning C1)", "German (B2/learning C1)", "German (fluent but not native)",
    "German (not native)", "German – not native but fluent", "German (C1 - no certificate)", "German (B1)",
    "fluent German", "German: C1, learning C2", "German (learning, B2)", "German (still learning, B1)",
    "German (B2, learning)"];
  const DOES_NOT = ["German (learning, A2)", "German (beginner, A2)", "German (A2, learning)", "German (basic, A2)",
    "A2 level German", "German language (A2)", "German: level A2", "Beginner's German", "a little German",
    "German (rudimentary)", "can't speak German", "German (learning C1)", "German (a little)", "not fluent in German"];
  const typed = (text) => speaksGerman({ languages: parseLanguages(`English, ${text}`) });
  const inCv = (text) => findLanguages(`LANGUAGES\nEnglish (C2)\n${text}\n`).includes("German");

  it("keeps a comma inside brackets in one entry", () => {
    expect(parseLanguages("English, German (learning, A2)")).toEqual(["English", "German (learning, A2)"]);
  });

  it("counts B1 and above, fluent and not native as speaking German", () => {
    for (const t of SPEAKS) expect(typed(t), t).toBe(true);
  });

  it("does not count A1/A2, basic, a little or learning with no higher level", () => {
    for (const t of DOES_NOT) expect(typed(t), t).toBe(false);
  });

  it("gives typed text and a CV the same answer", () => {
    for (const t of [...SPEAKS, ...DOES_NOT]) expect(typed(t), t).toBe(inCv(t));
  });

  it("reads \"nicht Muttersprache\" as \"not native\" (review of HIR-1063)", () => {
    expect(typed("Deutsch nicht Muttersprache")).toBe(true);
    expect(typed("Deutsch nicht Muttersprache, aber fließend")).toBe(true);
    expect(typed("Deutsch nicht Muttersprache")).toBe(typed("German not native"));
  });

  // Second review of HIR-1063: the "no" words that only mean "none" still leave German out
  // when they follow the name with no colon, as a two-column CV table flattens.
  it("reads a bare \"none\" after the name as \"German: none\"", () => {
    const NONE = ["German none", "German nil", "Deutsch kein", "Deutsch nein", "Deutsch keine Kenntnisse"];
    for (const t of NONE) {
      expect(typed(t), t).toBe(false);
      expect(inCv(t), t).toBe(false);
      expect(typed(t), t).toBe(typed("German: none"));
    }
    expect(findLanguages("Languages\nEnglish fluent\nGerman none")).toEqual(["English"]);
    for (const t of ["German not native", "German no certificate", "German and basic French"]) {
      expect(typed(t), t).toBe(true);
      expect(inCv(t), t).toBe(true);
    }
  });
});
