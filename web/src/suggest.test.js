// HIR-672: the profile drawer's suggested skills, ranked against the profile in the browser.
import { describe, expect, it } from "vitest";
import { SUGGEST_MAX, pickSuggestions, rankSuggestions, suggestFilters } from "./suggest.js";

// A pool as /api/skills/together sends it: most-asked first, with pair counts.
const pool = (skills, together = {}) => ({
  total: 100,
  skills: skills.map(([skill_id, count]) => ({ skill_id, display: skill_id, count, pct: count })),
  together,
});
const ids = (rows) => rows.map((s) => s.skill_id);

describe("the ranking", () => {
  it("prefers a skill asked often and asked beside the profile's skills over one only asked often", () => {
    // sql is the most asked of all, but never beside python; docker is asked less, mostly beside it.
    const p = pool([["sql", 60], ["docker", 40], ["rust", 5]], {
      sql: { excel: 50 }, docker: { python: 30 }, rust: { python: 2 },
    });
    expect(ids(rankSuggestions(p, ["python"]))).toEqual(["docker", "rust", "sql"]);
    // And between two skills asked beside the profile equally, the more-asked one first.
    const tie = pool([["a", 10], ["b", 30]], { a: { python: 5 }, b: { python: 5 } });
    expect(ids(rankSuggestions(tie, ["python"]))).toEqual(["b", "a"]);
  });

  it("adds up the jobs shared with each of the profile's skills", () => {
    const p = pool([["x", 50], ["y", 20]], { x: { python: 6 }, y: { python: 4, docker: 4 } });
    expect(rankSuggestions(p, ["python"]).map((s) => [s.skill_id, s.score])).toEqual([["x", 6], ["y", 4]]);
    expect(rankSuggestions(p, ["python", "docker"]).map((s) => [s.skill_id, s.score])).toEqual([["y", 8], ["x", 6]]);
  });

  it("leaves out the profile's own skills, and with no skills is simply the most-asked", () => {
    const p = pool([["python", 80], ["sql", 60], ["docker", 40]], { sql: { python: 9 } });
    expect(ids(rankSuggestions(p, ["python"]))).toEqual(["sql", "docker"]);
    expect(ids(rankSuggestions(p, []))).toEqual(["python", "sql", "docker"]);
    expect(rankSuggestions(null, [])).toEqual([]);
  });
});

describe("the row", () => {
  const ten = [...Array(10)].map((_, i) => [`s${i}`, 100 - i]);

  it("holds six of the most-asked when the profile has no skills", () => {
    expect(pickSuggestions(pool(ten), [])).toEqual(["s0", "s1", "s2", "s3", "s4", "s5"]);
  });

  it("stays between four and six while there are skills to suggest", () => {
    // Every pool skill asked beside python: six, never more.
    const all = Object.fromEntries(ten.map(([id]) => [id, { python: 3 }]));
    expect(pickSuggestions(pool(ten, all), ["python"])).toHaveLength(SUGGEST_MAX);
    // Only two asked beside it: those two, then the most-asked, up to four.
    const two = pool(ten, { s7: { python: 2 }, s9: { python: 1 } });
    expect(pickSuggestions(two, ["python"])).toEqual(["s7", "s9", "s0", "s1"]);
    // Five related: five.
    const five = Object.fromEntries(ten.slice(0, 5).map(([id]) => [id, { python: 1 }]));
    expect(pickSuggestions(pool(ten, five), ["python"])).toHaveLength(5);
    // Every profile size, from none to the whole pool taken, with every skill asked beside
    // every other: six, until fewer than six are left, then all that are left.
    const dense = Object.fromEntries(ten.map(([a]) => [a, Object.fromEntries(ten.map(([b]) => [b, 1]))]));
    const sizes = ten.map((_, n) => pickSuggestions(pool(ten, dense), ids(pool(ten).skills).slice(0, n)).length);
    expect(sizes).toEqual([6, 6, 6, 6, 6, 5, 4, 3, 2, 1]);
  });

  it("refills after an add, keeping the other chips in place and bringing in skills asked beside the new one", () => {
    // python is in the profile; s0–s5 are on the row. rag is rarely asked, but almost always
    // beside s2: adding s2 brings it in, at the end, and the other five stay where they were.
    const p = pool([...ten, ["rag", 8]], {
      ...Object.fromEntries(ten.map(([id]) => [id, { python: 1 }])),
      rag: { s2: 8 },
    });
    const before = pickSuggestions(p, ["python"]);
    expect(before).toEqual(["s0", "s1", "s2", "s3", "s4", "s5"]);
    const after = pickSuggestions(p, ["python", "s2"], before);
    expect(after).toEqual(["s0", "s1", "s3", "s4", "s5", "rag"]);
    expect(after).toHaveLength(SUGGEST_MAX);
  });
});

describe("which jobs are asked about", () => {
  it("the role's jobs in the city on screen, else Berlin's, counting required skills", () => {
    expect(suggestFilters("ML engineer", ["Munich"])).toMatchObject({ cities: ["Munich"], families: ["ml-engineer"], requirement: "required", window: "open" });
    expect(suggestFilters("Forward deployed engineer", ["London"])).toMatchObject({ cities: ["London"], families: ["forward-deployed-engineer"] });
    expect(suggestFilters("Data engineer", ["Hamburg"])).toMatchObject({ cities: ["Hamburg"], families: ["data-engineer"] });
    expect(suggestFilters("ML platform", ["Berlin"])).toMatchObject({ cities: ["Berlin"], families: ["ml-platform"] });
    expect(suggestFilters("LLM / applied scientist", [])).toMatchObject({ cities: ["Berlin"], families: ["research"] });
    expect(suggestFilters("Other", ["Berlin"]).families).toEqual([]);
    expect(suggestFilters("", undefined)).toMatchObject({ cities: ["Berlin"], families: [] });
  });
});
