import { describe, expect, it } from "vitest";
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { filterSkills, matchSkill } from "./skillMatch.js";

const TAXONOMY_PATH = fileURLToPath(new URL("../../taxonomy/skills.json", import.meta.url));
const TAXONOMY = JSON.parse(readFileSync(TAXONOMY_PATH, "utf8"));
const ALIASES = Object.fromEntries(TAXONOMY.skills.map((s) => [s.id, s.aliases || []]));
const ROWS = TAXONOMY.skills.map((s) => ({ skill_id: s.id, display: s.display }));

describe("skillMatch short-name aliases (HIR-618)", () => {
  it("finds Kubernetes when typing k8s", () => {
    expect(matchSkill("Kubernetes", ALIASES.kubernetes, "k8s")).toBe(true);
    const ids = filterSkills(ROWS, ALIASES, "k8s").map((r) => r.skill_id);
    expect(ids).toContain("kubernetes");
  });

  it("finds scikit-learn via sklearn and TensorFlow via keras / tf.keras", () => {
    expect(filterSkills(ROWS, ALIASES, "sklearn").map((r) => r.skill_id)).toContain("scikit-learn");
    expect(filterSkills(ROWS, ALIASES, "keras").map((r) => r.skill_id)).toContain("tensorflow");
    expect(filterSkills(ROWS, ALIASES, "tf.keras").map((r) => r.skill_id)).toContain("tensorflow");
  });
});
