// HIR-661: "Fill from your CV" on the six walk-through personas' CVs (the synthetic user
// panel, HIR-417). Each CV is plain text in fixtures/persona-cvs/. The degree and German
// must come out as the CV states them; the skills the persona runs missed must be ticked.
// Level is the visitor's own pick, by design, so it is not read from the CV.
import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";
import { readCvProfile } from "./cvProfile.js";
import { matchCvSkills } from "./cvSkills.js";

const cv = (name) => readFileSync(new URL(`./fixtures/persona-cvs/${name}.txt`, import.meta.url), "utf8");
// The real skill list, as the browser holds it.
const taxonomy = JSON.parse(readFileSync(new URL("../../taxonomy/skills.json", import.meta.url), "utf8")).skills;
const skills = (name) => matchCvSkills(cv(name), taxonomy).ids;

// What each CV states. German: does the profile count them as speaking it? A2 does not
// (HIR-790), and "No German" does not.
const STATED = {
  lena: { degree: "master", germanSpoken: true },       // Erstes Staatsexamen
  arjun: { degree: "master", germanSpoken: false },     // M.Tech; "No German"
  sophie: { degree: "master", germanSpoken: true },     // MSc Statistics; German (native)
  kofi: { degree: "master", germanSpoken: false },      // MSc Data Science; German (A2)
  mia: { degree: "", germanSpoken: true },              // Bachelor's expected 03/2027: not finished
  daniel: { degree: "bachelor", germanSpoken: true },   // B.Sc.; German (B2)
};

describe("the six persona CVs", () => {
  for (const [name, want] of Object.entries(STATED)) {
    it(`${name}: degree and German as the CV says`, () => {
      const { degree, languages } = readCvProfile(cv(name));
      expect(degree.level).toBe(want.degree);
      expect(languages.includes("German")).toBe(want.germanSpoken);
    });
  }

  it("reads the fields the CVs write after the degree", () => {
    expect(readCvProfile(cv("arjun")).degree.field).toBe("Computer Science");
    expect(readCvProfile(cv("kofi")).degree.field).toBe("Data Science");
    expect(readCvProfile(cv("daniel")).degree.field).toBe("Computer Science");
  });

  it("Lena: regression, classification and scikit-learn tick Machine Learning", () => {
    expect(skills("lena")).toContain("machine-learning");
  });

  it("Arjun: Go is ticked, and A/B testing is not read as Software Testing", () => {
    const got = skills("arjun");
    expect(got).toContain("go");
    expect(got).toContain("a-b-testing");
    expect(got).not.toContain("testing");
  });

  it("Daniel: system design ticks Software Architecture", () => {
    expect(skills("daniel")).toContain("software-architecture");
  });

  // HIR-1025: Mia is looking for a role "from spring" (the season); Daniel lists "Spring".
  it("Mia's spring is the season, Daniel's Spring is the framework", () => {
    expect(skills("mia")).not.toContain("spring-boot");
    expect(skills("daniel")).toContain("spring-boot");
  });

  // HIR-1024: Kofi's header names two roles as one title.
  it("Kofi's \"Junior Data Scientist / ML Engineer\" gives the Data scientist role", () => {
    expect(readCvProfile(cv("kofi")).role).toBe("Data scientist");
  });

  // HIR-1115: Daniel's RAG assistant "runs in production for ~40 analysts"; no other
  // persona says they shipped to production.
  it("only Daniel's CV answers \"Shipped to production?\"", () => {
    for (const name of Object.keys(STATED)) expect(readCvProfile(cv(name)).production).toBe(name === "daniel");
  });

  it("does not read a level from any CV", () => {
    for (const name of Object.keys(STATED)) expect(readCvProfile(cv(name))).not.toHaveProperty("seniority");
  });
});
