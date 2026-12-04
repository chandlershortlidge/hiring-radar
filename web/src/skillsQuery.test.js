// HIR-271: filters set on a city's page (seniority, the time window, ...) stayed in the
// page's state and quietly reached the home page's numbers after "All markets". Home
// always asks at the defaults; only the family picked on home itself is kept.
import { describe, it, expect } from "vitest";
import { DEFAULT, skillsQuery } from "./App.jsx";

const dashboard = { ...DEFAULT, cities: ["Berlin"], seniorities: ["senior"], window: "90d",
  requirement: "any", german: "required", degree: "required", production: "required",
  skillIds: ["python"], families: [] };

describe("what the skills request asks for", () => {
  it("is the defaults on home, whatever a city's page had set", () => {
    expect(skillsQuery("home", dashboard)).toEqual(DEFAULT);
  });

  it("keeps the family picked on home (HIR-197)", () => {
    expect(skillsQuery("home", { ...dashboard, families: ["data"] })).toEqual({ ...DEFAULT, families: ["data"] });
  });

  it("leaves a city's own filters as they are", () => {
    expect(skillsQuery("city", dashboard)).toBe(dashboard);
    expect(skillsQuery("compare", dashboard)).toBe(dashboard);
  });
});
