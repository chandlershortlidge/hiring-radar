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
import { consumePageSlice, pageLeft, pageReach, requestLimit, startLoadMore } from "./jobListPaging.js";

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

  it("followProfile never overwrites a menu key the visitor changed away from before, and never moves german", () => {
    check(fc.property(menuArb, menuArb, menuArb, (current, before, after) => {
      const patch = followProfile(current, before, after);
      expect("german" in patch).toBe(false);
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

describe("jobListPaging.js pure pagination invariants (HIR-1247)", () => {
  const MAX_LIMIT = 200;

  it("shows every original job once when jobs arrive above and later close between pages", () => {
    const stepArb = fc.record({
      insert: fc.integer({ min: 0, max: 6 }),
      closeInserted: fc.integer({ min: 0, max: 6 }),
    });

    check(
      fc.property(
        fc.integer({ min: 2, max: 20 }),
        fc.integer({ min: 3, max: 70 }),
        fc.array(stepArb, { minLength: 1, maxLength: 12 }),
        (pageSize, initialCount, steps) => {
          const originalIds = Array.from({ length: initialCount }, (_, i) => i + 1);
          let inserted = [];
          let nextNewId = 10000;
          const serverList = () => [...inserted, ...originalIds].map((id) => ({ id }));

          // Page 1
          const first = serverList();
          let page = {
            jobs: first.slice(0, pageSize),
            total: first.length,
            nextOffset: undefined,
            repeats: 0,
          };

          const hidden = new Set();
          let stepIdx = 0;
          let clicks = 0;
          while (pageLeft(page.total, page.jobs.length, 0, page.repeats) > 0 && clicks < 100) {
            clicks += 1;
            if (stepIdx < steps.length) {
              const action = steps[stepIdx];
              stepIdx += 1;
              for (let i = 0; i < action.insert; i += 1) {
                inserted = [nextNewId++, ...inserted];
              }
              if (action.closeInserted > 0 && inserted.length > 0) {
                const loadedIds = new Set(page.jobs.map((j) => j.id));
                let toClose = action.closeInserted;
                inserted = inserted.filter((id) => {
                  if (toClose > 0 && !loadedIds.has(id)) {
                    toClose -= 1;
                    return false;
                  }
                  return true;
                });
              }
            }

            const left = pageLeft(page.total, page.jobs.length, 0, page.repeats);
            let cursor = startLoadMore({
              nextOffset: page.nextOffset,
              loadedCount: page.jobs.length,
              repeats: page.repeats,
              need: Math.min(pageSize, left),
            });
            const have = new Set(page.jobs.map((j) => j.id));
            const ahead = new Set();
            const got = [];
            const current = serverList();

            let iters = 0;
            do {
              iters += 1;
              expect(iters).toBeLessThanOrEqual(50);
              const limit = requestLimit({
                need: cursor.need,
                aheadCount: ahead.size,
                skipLeft: cursor.skipLeft,
                pageSize,
                maxLimit: MAX_LIMIT,
              });
              expect(limit).toBeGreaterThanOrEqual(1);
              expect(limit).toBeLessThanOrEqual(MAX_LIMIT);
              expect(cursor.offset).toBeGreaterThanOrEqual(0);

              const slice = current.slice(cursor.offset, cursor.offset + limit);
              cursor = consumePageSlice({
                jobs: slice,
                total: current.length,
                need: cursor.need,
                offset: cursor.offset,
                skipLeft: cursor.skipLeft,
                have,
                hidden,
                ahead,
                got,
              });
            } while (!cursor.done);

            page = {
              jobs: [...page.jobs, ...got],
              total: current.length,
              nextOffset: cursor.offset,
              repeats: cursor.repeats,
            };

            const loadedIds = page.jobs.map((j) => j.id);
            expect(new Set(loadedIds).size).toBe(loadedIds.length);
            expect(page.repeats).toBeGreaterThanOrEqual(0);
            expect(pageReach(page.total, page.repeats)).toBeGreaterThanOrEqual(0);
          }

          expect(pageLeft(page.total, page.jobs.length, 0, page.repeats)).toBe(0);
          const finalIds = new Set(page.jobs.map((j) => j.id));
          for (const id of originalIds) {
            expect(finalIds.has(id)).toBe(true);
          }
        },
      ),
    );
  });

  it("pages a stable list with archived jobs in contiguous non-overlapping offsets", () => {
    check(
      fc.property(
        fc.integer({ min: 5, max: 20 }),
        fc.integer({ min: 1, max: 75 }),
        fc.array(fc.integer({ min: 1, max: 75 }), { maxLength: 30 }),
        (pageSize, total, rawArchived) => {
          const server = Array.from({ length: total }, (_, i) => ({ id: i + 1 }));
          const hidden = new Set(rawArchived.filter((id) => id <= total));

          let page = {
            jobs: server.slice(0, pageSize),
            total,
            nextOffset: undefined,
            repeats: 0,
          };

          let expectedOffset = page.jobs.length;
          let clicks = 0;
          while (clicks < 50) {
            const loaded = new Set(page.jobs.map((j) => j.id));
            const aheadIds = [...hidden].filter((id) => !loaded.has(id));
            const left = pageLeft(page.total, page.jobs.length, aheadIds.length, page.repeats);
            if (left === 0) break;
            clicks += 1;

            let cursor = startLoadMore({
              nextOffset: page.nextOffset,
              loadedCount: page.jobs.length,
              repeats: page.repeats,
              need: Math.min(pageSize, left),
            });
            expect(cursor.offset).toBe(expectedOffset);
            expect(cursor.skipLeft).toBe(0);

            const have = new Set(loaded);
            const ahead = new Set(aheadIds);
            const got = [];
            do {
              const limit = requestLimit({
                need: cursor.need,
                aheadCount: ahead.size,
                skipLeft: cursor.skipLeft,
                pageSize,
                maxLimit: MAX_LIMIT,
              });
              const slice = server.slice(cursor.offset, cursor.offset + limit);
              cursor = consumePageSlice({
                jobs: slice,
                total,
                need: cursor.need,
                offset: cursor.offset,
                skipLeft: cursor.skipLeft,
                have,
                hidden,
                ahead,
                got,
              });
            } while (!cursor.done);

            page = {
              jobs: [...page.jobs, ...got],
              total,
              nextOffset: cursor.offset,
              repeats: cursor.repeats,
            };
            expect(page.repeats).toBe(0);
            expectedOffset = cursor.offset;
          }

          const visible = page.jobs.filter((j) => !hidden.has(j.id)).map((j) => j.id);
          const expectedVisible = server.filter((j) => !hidden.has(j.id)).map((j) => j.id);
          expect(visible).toEqual(expectedVisible);
        },
      ),
    );
  });
});
