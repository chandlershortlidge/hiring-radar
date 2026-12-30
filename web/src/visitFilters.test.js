// @vitest-environment jsdom
// HIR-671 (spec §7): what the profile sets, and how long a change on the page lasts.
import { beforeEach, describe, expect, it } from "vitest";
import { followProfile, languageLabel, profileFilters, readVisit, seniorityLabel, toggleLevel, writeVisit } from "./visitFilters.js";
import { EMPTY, roleFamily } from "./profile.js";

const DEFAULT = { seniorities: [], requirement: "required", window: "open", german: "any", degree: "any", production: "any", text: "", cities: [] };
const WINDOWS = ["open", "30d", "90d", "all"];
const profile = (extra) => ({ ...EMPTY, ...extra });

describe("the filters a profile sets", () => {
  it("are none without a profile", () => {
    expect(profileFilters(null, DEFAULT)).toEqual({ seniorities: [], german: "any", degree: "any", production: "any", window: "open", text: "" });
  });

  it("are the profile's levels, plus jobs that name no level, in menu order", () => {
    expect(profileFilters(profile({ seniority: ["mid", "junior"] }), DEFAULT).seniorities).toEqual(["junior", "mid", "unstated"]);
    expect(profileFilters(profile({ seniority: [] }), DEFAULT).seniorities).toEqual([]);
  });

  it("never hides German-required jobs, whatever languages are on the profile (HIR-1143)", () => {
    expect(profileFilters(profile({ languages: ["English"] }), DEFAULT).german).toBe("any");
    expect(profileFilters(profile({ languages: ["English", "german "] }), DEFAULT).german).toBe("any");
    expect(profileFilters(profile({ languages: [] }), DEFAULT).german).toBe("any");
    expect(profileFilters(profile({ languages: ["English", "Deutsch"] }), DEFAULT).german).toBe("any");
    expect(profileFilters(profile({ languages: ["German (C1)"] }), DEFAULT).german).toBe("any");
    expect(profileFilters(profile({ languages: ["No German"] }), DEFAULT).german).toBe("any");
  });

  it("never narrow by degree or production experience, whatever the profile says", () => {
    const f = profileFilters(profile({ degree: "", production: false, seniority: ["junior"] }), DEFAULT);
    expect([f.degree, f.production, f.window, f.text]).toEqual(["any", "any", "open", ""]);
  });

  it("start the page on the profile's role", () => {
    expect(roleFamily("AI engineer")).toBe("ai-engineer");
    expect(roleFamily("ML engineer")).toBe("ml-engineer");
    expect(roleFamily("Forward deployed engineer")).toBe("forward-deployed-engineer");
    expect(roleFamily("Data scientist")).toBe("data-scientist");
    expect(roleFamily("Data engineer")).toBe("data-engineer");
    expect(roleFamily("ML platform")).toBe("ml-platform");
    expect(roleFamily("LLM / applied scientist")).toBe("research");
    expect(roleFamily("Other")).toBeNull();
    expect(roleFamily("")).toBeNull();
  });
});

describe("a change on the page", () => {
  beforeEach(() => sessionStorage.clear());
  const base = profileFilters(profile({ seniority: ["junior"], languages: ["English"] }), DEFAULT);

  it("lasts for the visit", () => {
    expect(readVisit(base, WINDOWS)).toBeNull();
    writeVisit(base, { ...base, seniorities: ["senior"] });
    expect(readVisit(base, WINDOWS).seniorities).toEqual(["senior"]);
  });

  it("is dropped once a different seniority profile is saved, but kept when only languages change", () => {
    writeVisit(base, { ...base, seniorities: ["senior"], german: "not_required" });
    const withGerman = profileFilters(profile({ seniority: ["junior"], languages: ["English", "German"] }), DEFAULT);
    expect(readVisit(withGerman, WINDOWS).german).toBe("not_required");
    const senior = profileFilters(profile({ seniority: ["senior"], languages: ["English"] }), DEFAULT);
    expect(readVisit(senior, WINDOWS)).toBeNull();
  });

  it("never brings back a value the server would refuse", () => {
    sessionStorage.setItem("hiring-radar.filters.visit", JSON.stringify({ from: base,
      menus: { seniorities: ["lead", "mid"], german: "fluent", degree: "required", window: "forever", text: 3 } }));
    const v = readVisit(base, WINDOWS);
    expect(v).toEqual({ ...base, seniorities: ["mid"], degree: "required" });
  });

  it("survives a broken stored value", () => {
    sessionStorage.setItem("hiring-radar.filters.visit", "{");
    expect(readVisit(base, WINDOWS)).toBeNull();
  });
});

describe("the chip words", () => {
  it("name the levels, and 'Not stated' only when it is alone", () => {
    expect(seniorityLabel([])).toBe("Any level");
    expect(seniorityLabel(["mid", "junior", "unstated"])).toBe("Junior + Mid");
    expect(seniorityLabel(["junior", "intern"])).toBe("Intern + Junior");
    expect(seniorityLabel(["unstated"])).toBe("Level not stated");
  });

  it("treat every option on as any level", () => {
    expect(toggleLevel(["intern", "junior", "mid", "unstated"], "senior")).toEqual([]);
    expect(toggleLevel(["junior"], "junior")).toEqual([]);
    expect(toggleLevel([], "mid")).toEqual(["mid"]);
  });

  it("describe only the German switch, never the profile's languages (HIR-1143)", () => {
    expect(languageLabel("any")).toBe("Any language");
    expect(languageLabel("not_required")).toBe("No German required");
    expect(languageLabel("required")).toBe("German: required");
  });
});

// HIR-790: a profile saved during the visit moves only the menus the visitor left alone.
// HIR-1143: the German filter is never moved by a profile.
describe("followProfile", () => {
  const none = profileFilters(null, DEFAULT);
  const juniorMid = profileFilters(profile({ seniority: ["junior", "mid"], languages: ["English", "German"] }), DEFAULT);

  it("moves untouched seniority but never moves german", () => {
    expect(followProfile({ ...DEFAULT, ...none }, none, juniorMid)).toEqual({ seniorities: ["junior", "mid", "unstated"] });
    const english = profileFilters(profile({ languages: ["English"] }), DEFAULT);
    expect(followProfile({ ...DEFAULT, ...none }, none, english)).toEqual({});
    // Even if a caller passes differing german values directly, followProfile skips german.
    expect(followProfile({ ...DEFAULT, ...none }, { ...none, german: "any" }, { ...none, german: "not_required" })).toEqual({});
  });

  it("never moves a menu the visitor set by hand", () => {
    const hand = { ...DEFAULT, ...none, seniorities: ["junior"], german: "not_required" };
    expect(followProfile(hand, none, juniorMid)).toEqual({});
  });

  it("compares the levels as a set, so their order is not a change by hand", () => {
    const current = { ...DEFAULT, ...juniorMid, seniorities: ["unstated", "mid", "junior"] };
    const senior = profileFilters(profile({ seniority: ["senior"], languages: ["English", "German"] }), DEFAULT);
    expect(followProfile(current, juniorMid, senior)).toEqual({ seniorities: ["senior", "unstated"] });
  });
});
