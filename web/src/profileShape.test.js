// HIR-668: the profile holds several levels, a list of languages and a degree field. A
// profile saved before that is converted once, the first time it is read, and must answer
// every fit check exactly as it did. localStorage is a plain in-memory stub here.
import { beforeEach, describe, expect, it } from "vitest";
import { EMPTY, fails, gates, loadProfile, speaksGerman, storeProfile, toCurrent } from "./profile.js";

const store = new Map();
globalThis.localStorage = {
  getItem: (k) => (store.has(k) ? store.get(k) : null),
  setItem: (k, v) => store.set(k, String(v)),
  removeItem: (k) => store.delete(k),
};
beforeEach(() => store.clear());

const OLD_KEY = "hiring-radar.profile.v1";
const KEY = "hiring-radar.profile.v2";
// A profile as the site saved it before HIR-668.
const old = (o = {}) => ({ role: "AI engineer", seniority: "mid", german: false, degree: "bachelor", production: true, skills: ["python", "rag"], ...o });

describe("an old saved profile", () => {
  it.each([
    ["junior", ["junior"]], ["mid", ["mid"]], ["senior", ["senior"]], ["", []],
  ])("with seniority %j gets the levels %j", (seniority, want) => {
    expect(toCurrent(old({ seniority })).seniority).toEqual(want);
  });

  it.each([
    [true, ["English", "German"]], [false, ["English"]], [undefined, ["English"]],
  ])("with professional German %j gets the languages %j", (german, want) => {
    expect(toCurrent(old({ german })).languages).toEqual(want);
  });

  it.each(["", "bachelor", "master", "phd"])("keeps the degree %j, with an empty field", (degree) => {
    const p = toCurrent(old({ degree }));
    expect(p.degree).toBe(degree);
    expect(p.degree_field).toBe("");
  });

  it("keeps role, production and skills, and drops the German yes/no", () => {
    expect(toCurrent(old({ production: false }))).toEqual({
      role: "AI engineer", seniority: ["mid"], languages: ["English"], degree: "bachelor", degree_field: "",
      production: false, skills: ["python", "rag"],
    });
    expect(toCurrent(old())).not.toHaveProperty("german");
  });

  it("is converted on first read, stored in the new shape, and the old copy left for a rollback", () => {
    store.set(OLD_KEY, JSON.stringify(old({ german: true })));
    const p = loadProfile();
    expect(p).toEqual(toCurrent(old({ german: true })));
    expect(JSON.parse(store.get(KEY))).toEqual(p);
    expect(JSON.parse(store.get(OLD_KEY))).toEqual(old({ german: true }));
    expect(loadProfile()).toEqual(p);   // the second read takes the converted copy
  });

  it("is gone once the profile is saved or cleared, so a cleared profile stays cleared", () => {
    store.set(OLD_KEY, JSON.stringify(old()));
    storeProfile(null);
    expect(loadProfile()).toBeNull();
    store.set(OLD_KEY, JSON.stringify(old()));
    storeProfile({ ...EMPTY, seniority: ["junior"] });
    expect(store.has(OLD_KEY)).toBe(false);
    expect(loadProfile().seniority).toEqual(["junior"]);
  });
});

describe("a new profile", () => {
  const fresh = { role: "ML engineer", seniority: ["junior", "mid"], languages: ["English", "German", "Spanish"],
    degree: "master", degree_field: "Journalism", production: false, skills: ["python"] };

  it("round-trips unchanged", () => {
    storeProfile(fresh);
    expect(loadProfile()).toEqual(fresh);
    expect(toCurrent(fresh)).toEqual(fresh);
  });

  it("is read as no profile when nothing or something unreadable is stored", () => {
    expect(loadProfile()).toBeNull();
    store.set(KEY, "{not json");
    expect(loadProfile()).toBeNull();
  });
});

// The old checks, as they were before HIR-668, for comparison.
function oldFails(profile, job, gate) {
  if (gate === "german") return job.german === "required" && !profile.german;
  if (gate === "seniority") {
    const level = job.seniority || (/\bsenior\b/i.test(job.title) ? "senior" : /\bjunior\b/i.test(job.title) ? "junior" : null);
    return Boolean(profile.seniority && level && level !== profile.seniority);
  }
  return fails(profile, job, gate);   // production and degree did not change
}

describe("the German and seniority checks, for every old profile and job", () => {
  const profiles = [];
  for (const seniority of ["", "junior", "mid", "senior"])
    for (const german of [true, false, undefined])
      for (const production of [true, false])
        for (const degree of ["", "bachelor", "phd"]) profiles.push(old({ seniority, german, production, degree }));
  const jobs = [];
  for (const german of [null, "required", "nice_to_have"])
    for (const seniority of [null, "junior", "mid", "senior"])
      for (const title of ["AI Engineer", "Senior AI Engineer", "Junior AI Engineer"])
        for (const production of [null, "required"])
          jobs.push({ title, german, seniority, production, degree: "master", degree_requirement: "required", degree_or_equivalent: false });

  it("give the same answer after the conversion as before it", () => {
    let compared = 0;
    for (const p of profiles) {
      const now = toCurrent(p);
      expect(speaksGerman(now)).toBe(Boolean(p.german));   // the job pane's "German a plus" tick
      for (const j of jobs) {
        expect(gates(now, j)).toEqual(["german", "production", "degree", "seniority"].filter((g) => oldFails(p, j, g)));
        compared++;
      }
    }
    expect(compared).toBe(72 * 72);
  });
});

describe("the new checks", () => {
  const job = (o) => ({ title: "AI Engineer", german: null, seniority: null, ...o });
  it("let a job through when its level is any of the profile's levels", () => {
    const p = { ...EMPTY, seniority: ["junior", "mid"] };
    expect(fails(p, job({ seniority: "mid" }), "seniority")).toBe(false);
    expect(fails(p, job({ seniority: "junior" }), "seniority")).toBe(false);
    expect(fails(p, job({ seniority: "senior" }), "seniority")).toBe(true);
    expect(fails({ ...p, seniority: [] }, job({ seniority: "senior" }), "seniority")).toBe(false);
  });

  it("find German in the languages list in any case, and nothing else counts", () => {
    const ask = job({ german: "required" });
    expect(fails({ ...EMPTY, languages: ["english", " german "] }, ask, "german")).toBe(false);
    expect(fails({ ...EMPTY, languages: ["English", "Spanish"] }, ask, "german")).toBe(true);
    expect(fails({ ...EMPTY, languages: [] }, ask, "german")).toBe(true);
  });
});
