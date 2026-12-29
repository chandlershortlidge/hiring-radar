import { describe, expect, it } from "vitest";
import {
  ALL_GERMANY, COMPARE_DEFAULT, COMPARE_MAX, FAMILIES, FAMILY_LABELS, PLACES, PLACE_GROUPS, PLACE_NAMES,
  compareAdd, compareListCities, compareRemove, familyLabel, isNew, listFilters, placeBySlug, placeCities, placeMatches, timeAgo,
} from "./format.js";

describe("every place carries a slug and a group (HIR-188)", () => {
  it("still lists every collected place, EU-remote and New York included", () => {
    expect(PLACE_NAMES).toEqual(["Berlin", "Hamburg", "Frankfurt", "Munich", "Remote (EU)", "San Francisco", "New York", "Austin", "Boston", "Seattle", "Los Angeles", "Chicago", "San Jose", "London", "Amsterdam"]);
  });

  it("gives each place a unique slug and a group the picker knows", () => {
    const slugs = PLACES.map((p) => p.slug);
    expect(new Set(slugs).size).toBe(slugs.length);
    for (const p of PLACES) {
      expect(p.slug).toMatch(/^[a-z0-9-]+$/);
      expect(PLACE_GROUPS).toContain(p.group);
    }
  });

  it("finds a place by its slug, and nothing for a slug we do not have", () => {
    expect(placeBySlug("berlin").name).toBe("Berlin");
    expect(placeBySlug("atlantis")).toBeNull();
  });

  it("turns 'all of Germany' into every German place, and a city into just itself", () => {
    expect(placeCities(ALL_GERMANY.slug)).toEqual(["Berlin", "Hamburg", "Frankfurt", "Munich"]);
    expect(placeCities("san-francisco")).toEqual(["San Francisco"]);
    expect(placeCities("atlantis")).toEqual([]);
  });

  it("searches a place by name, country and alias", () => {
    const sf = placeBySlug("san-francisco");
    expect(placeMatches(sf, "")).toBe(true);
    expect(placeMatches(sf, "fran")).toBe(true);
    expect(placeMatches(sf, "sf")).toBe(true);
    expect(placeMatches(sf, "united")).toBe(true);
    expect(placeMatches(sf, "berlin")).toBe(false);
    expect(placeMatches(placeBySlug("berlin"), "germany")).toBe(true);
  });
});

describe("compare mode holds two or three places (HIR-188, was HIR-138's two sides)", () => {
  it("opens on Berlin vs San Francisco, the pair it had before", () => {
    expect(COMPARE_DEFAULT).toEqual(["Berlin", "San Francisco"]);
    for (const p of COMPARE_DEFAULT) expect(PLACE_NAMES).toContain(p);
  });

  it("adds a third place but not a fourth", () => {
    expect(compareAdd(["Berlin"], "New York")).toEqual(["Berlin", "New York"]);
    expect(compareAdd(["Berlin", "San Francisco"], "New York")).toEqual(["Berlin", "San Francisco", "New York"]);
    expect(compareAdd(["Berlin", "San Francisco", "New York"], "Remote (EU)")).toEqual(["Berlin", "San Francisco", "New York"]);
    expect(COMPARE_MAX).toBe(3);
  });

  it("never shows the same place twice", () => {
    expect(compareAdd(["Berlin", "San Francisco"], "Berlin")).toEqual(["Berlin", "San Francisco"]);
  });

  it("removes the place asked for, first one included", () => {
    expect(compareRemove(["Berlin", "San Francisco", "New York"], "Berlin")).toEqual(["San Francisco", "New York"]);
    expect(compareRemove(["Berlin", "San Francisco"], "San Francisco")).toEqual(["Berlin"]);
    expect(compareRemove(["Berlin", "San Francisco"], "New York")).toEqual(["Berlin", "San Francisco"]);
  });
});

describe("compare mode filters the job list to the compared cities (HIR-196)", () => {
  const base = { cities: [], compare: true, skillIds: ["langchain"], families: ["ai-engineer"], seniorities: ["senior"], window: "open" };

  it("puts the compared cities into the list's filters, two or three of them", () => {
    expect(listFilters(base, ["Berlin", "San Francisco"]).cities).toEqual(["Berlin", "San Francisco"]);
    expect(listFilters(base, ["Berlin", "San Francisco", "New York"]).cities).toEqual(["Berlin", "San Francisco", "New York"]);
  });

  it("keeps every other filter — skills, family, seniority — as it was", () => {
    const lf = listFilters(base, ["Berlin", "San Francisco"]);
    expect(lf.skillIds).toEqual(["langchain"]);
    expect(lf.families).toEqual(["ai-engineer"]);
    expect(lf.seniorities).toEqual(["senior"]);
    expect(lf.window).toBe("open");
    expect(lf.compare).toBe(true);
  });

  it("passes the single-city view through unchanged, the very same object", () => {
    const single = { ...base, compare: false, cities: ["Berlin"] };
    expect(listFilters(single, ["Berlin", "San Francisco"])).toBe(single);
  });

  it("expands a compared place that stands for several cities", () => {
    expect(compareListCities([ALL_GERMANY.name, "San Francisco"])).toEqual(["Berlin", "Hamburg", "Frankfurt", "Munich", "San Francisco"]);
    expect(compareListCities(["Berlin", "New York"])).toEqual(["Berlin", "New York"]);
  });
});

describe("the job family filter (HIR-186)", () => {
  // Picker order (Chandler, 29 Dec, HIR-1345): ML Platform second-to-last, Research at the
  // bottom of the roles, and "All jobs" last. Test name kept for rules_gate.
  it("offers the six families the server accepts, busiest first", () => {
    expect(FAMILIES).toEqual(["ai-engineer", "ml-engineer", "forward-deployed-engineer",
      "data-scientist", "data-engineer", "ml-platform", "research"]);
  });

  it("has a readable label for every family", () => {
    for (const f of FAMILIES) expect(FAMILY_LABELS[f]).toBeTruthy();
    expect(familyLabel("data-scientist")).toBe("Data Scientist");
    expect(familyLabel("data-engineer")).toBe("Data Engineer");
  });

  it("falls back to the stored value for a family it does not know", () => {
    expect(familyLabel("quantum-engineer")).toBe("quantum-engineer");
  });
});

describe("isNew", () => {
  const now = Date.parse("2026-12-01T12:00:00Z");
  it("marks a job stored in the last 24 hours", () => {
    expect(isNew("2026-12-01T11:00:00Z", now)).toBe(true);
    expect(isNew("2026-11-30T12:00:01Z", now)).toBe(true);
  });
  it("does not mark a job 24 hours old or older", () => {
    expect(isNew("2026-11-30T12:00:00Z", now)).toBe(false);
    expect(isNew("2026-11-29T09:00:00Z", now)).toBe(false);
  });
  it("does not mark a missing or future date", () => {
    expect(isNew(null, now)).toBe(false);
    expect(isNew("2026-12-02T12:00:00Z", now)).toBe(false);
  });
});

// HIR-626: every row date is relative, however old; the full date is the opened job's.
describe("timeAgo", () => {
  const NOW = Date.parse("2026-12-04T12:00:00Z");
  const ago = (hours) => timeAgo(new Date(NOW - hours * 3600 * 1000).toISOString(), NOW);
  const DAY = 24;

  it("counts minutes, hours and days while they are short", () => {
    expect(ago(0)).toBe("just now");
    expect(ago(0.5)).toBe("30 min ago");
    expect(ago(2)).toBe("2 h ago");
    expect(ago(3 * DAY)).toBe("3 days ago");
    expect(ago(13 * DAY)).toBe("13 days ago");
  });

  it("goes to weeks, months and years instead of a calendar date", () => {
    expect(ago(14 * DAY)).toBe("2 weeks ago");
    expect(ago(19 * DAY)).toBe("3 weeks ago");
    expect(ago(42 * DAY)).toBe("6 weeks ago");
    expect(ago(56 * DAY)).toBe("2 months ago");
    expect(ago(122 * DAY)).toBe("4 months ago");
    expect(ago(400 * DAY)).toBe("1 year ago");
    expect(ago(800 * DAY)).toBe("2 years ago");
  });

  it("is relative at every age, never a date", () => {
    for (let d = 0; d <= 1500; d += 1) expect(ago(d * DAY)).toMatch(/^(just now|\d+ (min|h|days?|weeks|months|years?) ago)$/);
  });

  it("shows a dash for a missing or unreadable date", () => {
    expect(timeAgo(null, NOW)).toBe("—");
    expect(timeAgo("not a date", NOW)).toBe("—");
  });
});
