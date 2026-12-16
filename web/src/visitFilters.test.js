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

  it("hide German-required jobs unless German is on the profile", () => {
    expect(profileFilters(profile({ languages: ["English"] }), DEFAULT).german).toBe("not_required");
    expect(profileFilters(profile({ languages: ["English", "german "] }), DEFAULT).german).toBe("any");
    expect(profileFilters(profile({ languages: [] }), DEFAULT).german).toBe("not_required");
    expect(profileFilters(profile({ languages: ["English", "Deutsch"] }), DEFAULT).german).toBe("any");   // HIR-841
    expect(profileFilters(profile({ languages: ["German (C1)"] }), DEFAULT).german).toBe("any");
  });

  it("never narrow by degree or production experience, whatever the profile says", () => {
    const f = profileFilters(profile({ degree: "", production: false, seniority: ["junior"] }), DEFAULT);
    expect([f.degree, f.production, f.window, f.text]).toEqual(["any", "any", "open", ""]);
  });

  it("start the page on the profile's role", () => {
    expect(roleFamily("AI engineer")).toBe("ai-engineer");
    expect(roleFamily("Data scientist")).toBe("data-scientist");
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

  it("is dropped once a different profile is saved", () => {
    writeVisit(base, { ...base, seniorities: ["senior"] });
    const withGerman = profileFilters(profile({ seniority: ["junior"], languages: ["English", "German"] }), DEFAULT);
    expect(readVisit(withGerman, WINDOWS)).toBeNull();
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
    expect(seniorityLabel(["unstated"])).toBe("Level not stated");
  });

  it("treat every option on as any level", () => {
    expect(toggleLevel(["junior", "mid", "unstated"], "senior")).toEqual([]);
    expect(toggleLevel(["junior"], "junior")).toEqual([]);
    expect(toggleLevel([], "mid")).toEqual(["mid"]);
  });

  it("name the profile's languages while the menu is as the profile set it", () => {
    const p = profile({ languages: ["English", "German"] });
    expect(languageLabel("any", p, true)).toBe("English, German");
    expect(languageLabel("not_required", p, false)).toBe("No German required");
    expect(languageLabel("any", null, false)).toBe("Any language");
  });
});

// HIR-790: a profile saved during the visit moves only the menus the visitor left alone.
describe("followProfile", () => {
  const none = profileFilters(null, DEFAULT);
  const juniorMid = profileFilters(profile({ seniority: ["junior", "mid"], languages: ["English", "German"] }), DEFAULT);

  it("moves every untouched menu the new profile sets differently", () => {
    expect(followProfile({ ...DEFAULT, ...none }, none, juniorMid)).toEqual({ seniorities: ["junior", "mid", "unstated"] });
    const english = profileFilters(profile({ languages: ["English"] }), DEFAULT);
    expect(followProfile({ ...DEFAULT, ...none }, none, english)).toEqual({ german: "not_required" });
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
