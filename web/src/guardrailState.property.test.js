// Pure-logic property tests for frontend state modules (HIR-1260, Layer 2).
// STRICTLY PURE LOGIC ONLY — zero React, DOM, or jsdom rendering.
//
// In PR CI (HR_FUZZ_PROFILE !== "nightly"): 50 deterministic runs with fixed seed 42.
// In nightly fuzzing (HR_FUZZ_PROFILE === "nightly"): 500 randomized runs.
import { describe, expect, it } from "vitest";
import fc from "fast-check";

import {
  ALL_GERMANY,
  DEGREE_FILTERS,
  FAMILIES,
  GERMAN_FILTERS,
  PLACES,
  PRODUCTION_FILTERS,
  SENIORITIES,
  SENIORITY_UNSTATED,
} from "./format.js";
import { HOME, parsePath, pathFor, withFamily } from "./routes.js";
import {
  cleanMenus,
  followProfile,
  MENU_KEYS,
  sameMenus,
  toggleLevel,
} from "./visitFilters.js";
import { clearChips, filterChips, textChip } from "./filterChips.js";
import { ageSection, completeSections, SECTIONS, splitByAge } from "./ageSections.js";

const NIGHTLY = process.env.HR_FUZZ_PROFILE === "nightly";
const RUNS = NIGHTLY ? { numRuns: 500 } : { numRuns: 50, seed: 42 };
const check = (property) => fc.assert(property, RUNS);

const PLACE_SLUGS = PLACES.map((p) => p.slug);
const COMPARE_PLACE_NAMES = PLACES.filter((p) => p.slug !== ALL_GERMANY.slug).map((p) => p.name);
const WINDOW_KEYS = ["7d", "30d", "all"];
const GERMAN_KEYS = Object.keys(GERMAN_FILTERS);
const DEGREE_KEYS = Object.keys(DEGREE_FILTERS);
const PRODUCTION_KEYS = Object.keys(PRODUCTION_FILTERS);
const ALL_SENIORITY_OPTS = [...SENIORITIES, SENIORITY_UNSTATED];

const DEFAULTS = {
  seniorities: [],
  german: "any",
  degree: "any",
  production: "any",
  window: "30d",
  text: "",
  skillIds: [],
};

const WINDOWS_LABELS = { "7d": "Last 7 days", "30d": "Last 30 days", all: "All" };

const menuArb = fc.record({
  seniorities: fc.uniqueArray(fc.constantFrom(...ALL_SENIORITY_OPTS), { maxLength: ALL_SENIORITY_OPTS.length }),
  german: fc.constantFrom(...GERMAN_KEYS),
  degree: fc.constantFrom(...DEGREE_KEYS),
  production: fc.constantFrom(...PRODUCTION_KEYS),
  window: fc.constantFrom(...WINDOW_KEYS),
  text: fc.constantFrom("", "rag", "  pytorch  ", "&&&", "llm agents"),
});

describe("routes.js pure path invariants", () => {
  it("parsePath(pathFor(route)) round-trips city routes cleanly", () => {
    const cityRouteArb = fc.record({
      place: fc.constantFrom(...PLACE_SLUGS),
      family: fc.constantFrom(null, ...FAMILIES),
      tab: fc.constantFrom(null, "market"),
      jobId: fc.option(fc.integer({ min: 1, max: 999999 }), { nil: null }),
    }).map((r) => ({
      ...HOME,
      view: "city",
      place: r.place,
      family: r.family,
      tab: r.tab,
      // A job pane is only open on the Jobs tab, never on Market.
      jobId: r.tab === "market" ? null : r.jobId,
    }));

    check(fc.property(cityRouteArb, (route) => {
      const path = pathFor(route);
      expect(parsePath(path)).toEqual(route);
    }));
  });

  it("parsePath(pathFor(route)) round-trips compare and static routes", () => {
    const compareArb = fc
      .uniqueArray(fc.constantFrom(...COMPARE_PLACE_NAMES), { minLength: 2, maxLength: 3 })
      .map((cities) => ({ ...HOME, view: "compare", cities, family: null }));

    const staticArb = fc.oneof(
      fc.constant(HOME),
      fc.constant({ ...HOME, view: "connect" }),
      fc.constant({ ...HOME, view: "account" }),
      fc.constant({ ...HOME, view: "about" }),
      fc.integer({ min: 1, max: 999999 }).map((jobId) => ({ ...HOME, view: "job", jobId })),
      compareArb,
    );

    check(fc.property(staticArb, (route) => {
      expect(parsePath(pathFor(route))).toEqual(route);
    }));
  });

  it("withFamily preserves city place and tab and never opens a nameless city", () => {
    check(
      fc.property(
        fc.constantFrom(...PLACE_SLUGS),
        fc.constantFrom(null, "market"),
        fc.constantFrom(null, ...FAMILIES),
        (place, tab, fam) => {
          const next = withFamily({ ...HOME, view: "city", place, tab }, fam);
          expect(next.view).toBe("city");
          expect(next.place).toBe(place);
          expect(next.tab).toBe(tab);
          expect(next.family).toBe(fam);
          expect(withFamily({ ...HOME, view: "city", place: null }, fam).view).toBe("home");
        },
      ),
    );
  });
});

describe("visitFilters.js pure filter normalization invariants", () => {
  it("cleanMenus is idempotent and always produces valid menu values", () => {
    const messyMenusArb = fc.record({
      seniorities: fc.oneof(
        fc.array(fc.constantFrom(...ALL_SENIORITY_OPTS, "bogus", "intern-99"), { maxLength: 6 }),
        fc.constant(null),
      ),
      german: fc.constantFrom(...GERMAN_KEYS, "invalid"),
      degree: fc.constantFrom(...DEGREE_KEYS, "invalid"),
      production: fc.constantFrom(...PRODUCTION_KEYS, "invalid"),
      window: fc.constantFrom(...WINDOW_KEYS, "999d"),
      text: fc.oneof(fc.string({ maxLength: 20 }), fc.constant(42)),
    });

    check(fc.property(messyMenusArb, (raw) => {
      const once = cleanMenus(raw, DEFAULTS, WINDOW_KEYS);
      const twice = cleanMenus(once, DEFAULTS, WINDOW_KEYS);
      expect(twice).toEqual(once);
      expect(GERMAN_KEYS).toContain(once.german);
      expect(DEGREE_KEYS).toContain(once.degree);
      expect(PRODUCTION_KEYS).toContain(once.production);
      expect(WINDOW_KEYS).toContain(once.window);
      expect(typeof once.text).toBe("string");
      for (const s of once.seniorities) {
        expect(ALL_SENIORITY_OPTS).toContain(s);
      }
    }));
  });

  it("toggleLevel never leaves every option turned on at once", () => {
    check(
      fc.property(
        fc.uniqueArray(fc.constantFrom(...ALL_SENIORITY_OPTS), { maxLength: ALL_SENIORITY_OPTS.length }),
        fc.constantFrom(...ALL_SENIORITY_OPTS),
        (on, level) => {
          const next = toggleLevel(on, level);
          expect(next.length).toBeLessThan(ALL_SENIORITY_OPTS.length);
        },
      ),
    );
  });

  it("followProfile never overwrites a menu key the visitor changed away from before", () => {
    check(fc.property(menuArb, menuArb, menuArb, (current, before, after) => {
      const patch = followProfile(current, before, after);
      for (const key of MENU_KEYS) {
        if (key in patch) {
          expect(sameMenus({ ...before, [key]: current[key] }, before)).toBe(true);
        }
      }
    }));
  });
});

describe("filterChips.js pure chip & clear invariants", () => {
  it("clearChips resets every chipped filter back to defaults and empties skillIds", () => {
    check(
      fc.property(
        menuArb,
        fc.array(fc.constantFrom("python", "rag", "pytorch"), { maxLength: 3 }),
        (menus, skillIds) => {
          const state = { ...menus, skillIds };
          const chips = [
            ...filterChips(state, DEFAULTS, WINDOWS_LABELS),
            ...(textChip(state) ? [textChip(state)] : []),
          ];
          const cleared = clearChips(chips)(state);
          expect(cleared.skillIds).toEqual([]);
          expect(cleared.seniorities).toEqual([]);
          expect(cleared.german).toBe(DEFAULTS.german);
          expect(cleared.degree).toBe(DEFAULTS.degree);
          expect(cleared.production).toBe(DEFAULTS.production);
          expect(cleared.window).toBe(DEFAULTS.window);
        },
      ),
    );
  });
});

describe("ageSections.js pure partitioning invariants", () => {
  it("splitByAge preserves total job count, uniqueness, order, and immutability", () => {
    const NOW = Date.UTC(2026, 11, 20, 12, 0, 0);
    const DAY_MS = 24 * 60 * 60 * 1000;
    const jobArb = fc.record({
      id: fc.integer({ min: 1, max: 100000 }),
      daysAgo: fc.oneof(fc.integer({ min: 0, max: 90 }), fc.constant(null)),
    }).map(({ id, daysAgo }) => ({
      id,
      first_seen: daysAgo === null ? null : new Date(NOW - daysAgo * DAY_MS).toISOString(),
    }));

    check(fc.property(fc.array(jobArb, { maxLength: 40 }), (jobs) => {
      const snapshot = jobs.map((j) => ({ ...j }));
      const sections = splitByAge(jobs, NOW);

      // Input array is never mutated.
      expect(jobs).toEqual(snapshot);

      // Total count is preserved with no duplicates and no drops.
      const flattened = sections.flatMap((s) => s.jobs);
      expect(flattened.length).toBe(jobs.length);

      // Every section is non-empty, in canonical SECTIONS order, and every job matches its bucket.
      const order = SECTIONS.map((s) => s.key);
      let prevIdx = -1;
      for (const sec of sections) {
        expect(sec.jobs.length).toBeGreaterThan(0);
        const idx = order.indexOf(sec.key);
        expect(idx).toBeGreaterThan(prevIdx);
        prevIdx = idx;
        for (const job of sec.jobs) {
          expect(ageSection(job, NOW)).toBe(sec.key);
        }
      }

      // Relative order inside each section matches input order.
      for (const sec of sections) {
        const expected = jobs.filter((j) => ageSection(j, NOW) === sec.key);
        expect(sec.jobs).toEqual(expected);
      }

      // When allLoaded is true, every section key is complete.
      expect(completeSections(jobs, true, NOW)).toEqual(new Set(order));
    }));
  });
});
